#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include <boring/cpu.h>
#include <boring/e1000.h>
#include <boring/net.h>
#include <boring/timer.h>

static unsigned failures;

static void check(bool ok, const char *name) {
    if (!ok) {
        (void)fprintf(stderr, "FAIL: %s\n", name);
        ++failures;
    }
}

void x86_64_pause(void) {}

enum e1000_result e1000_init(void) {
    return E1000_RESULT_NO_DEVICE;
}

bool e1000_send(const void *frame, size_t length) {
    (void)frame;
    (void)length;
    return false;
}

bool e1000_receive(void *frame, size_t capacity, size_t *length) {
    (void)frame;
    (void)capacity;
    if (length != NULL) {
        *length = 0U;
    }
    return true;
}

bool e1000_get_info(struct e1000_info *info) {
    if (info == NULL) {
        return false;
    }
    *info = (struct e1000_info){0};
    return true;
}

/* A modeled mode-2 down-counter, intentionally independent of IRQ ticks. */
static struct timer_stats fake_timer = {1193182U, 100U, 11932U, 99998U};
static uint16_t fake_count = 11932U;
static bool fake_counter_available = true;

bool timer_get_stats(struct timer_stats *stats) {
    if (stats == NULL) {
        return false;
    }
    *stats = fake_timer;
    return true;
}

bool timer_read_pit_count(uint16_t *count) {
    if ((count == NULL) || !fake_counter_available) {
        return false;
    }
    *count = fake_count;
    return true;
}

static void advance_pit(uint16_t counts) {
    const uint32_t zero_based = (uint32_t)fake_count - 1U;
    fake_count = (uint16_t)(((zero_based + fake_timer.divisor - counts) %
                            fake_timer.divisor) + 1U);
}

static void test_polled_clock(void) {
    struct timer_poll_clock clock;
    uint32_t remaining;
    uint32_t samples;

    fake_timer = (struct timer_stats){1000U, 10U, 100U, 10000U};
    fake_count = 90U;
    check(timer_poll_start(&clock), "polled timer start");
    advance_pit(10U);
    check(!timer_poll_expired(&clock, 11U), "timer waits 10 of 11ms");
    advance_pit(1U);
    check(timer_poll_expired(&clock, 11U) && clock.valid,
          "timer expires at 11ms");
    check(timer_poll_elapsed_ms(&clock) == 11U, "milliseconds units");

    fake_count = 5U;
    check(timer_poll_start(&clock), "timer start before wrap");
    advance_pit(7U);
    check(fake_count == 98U && timer_poll_elapsed_ms(&clock) == 7U,
          "PIT reload accounted for");

    /* Real PIT frequency: exactly 1,789,773 counts for a 1500ms deadline.
     * Sample intervals shorter than the mode-2 reload period. */
    fake_timer = (struct timer_stats){1193182U, 100U, 11932U, 99998U};
    fake_count = 11932U;
    check(timer_poll_start(&clock), "real frequency start");
    remaining = 1789772U;
    while (remaining > 0U) {
        const uint16_t step = (remaining > 5000U) ? 5000U :
            (uint16_t)remaining;
        advance_pit(step);
        check(!timer_poll_expired(&clock, 1500U), "not expired one count early");
        remaining -= step;
    }
    advance_pit(1U);
    check(timer_poll_expired(&clock, 1500U) && clock.valid,
          "real 1500ms deadline reached at exact oscillator count");
    check(timer_poll_elapsed_ms(&clock) == 1500U, "real frequency RTT units");

    fake_count = 100U;
    check(timer_poll_start(&clock), "stall test setup");
    for (samples = 0U; samples < 100000U; ++samples) {
        if (timer_poll_expired(&clock, 1500U)) {
            break;
        }
    }
    check(samples < 100000U && !clock.valid,
          "frozen clock terminates without false valid timeout");
    check(timer_poll_elapsed_ms(&clock) == UINT32_MAX,
          "stalled clock has no valid RTT");
    check(timer_poll_start(&clock), "bad sample test setup");
    fake_count = 11933U;
    check(timer_poll_expired(&clock, 1500U) && !clock.valid,
          "out-of-range counter fails closed");
    fake_count = 100U;
    check(timer_poll_start(&clock), "failed read test setup");
    fake_counter_available = false;
    check(timer_poll_expired(&clock, 1500U) && !clock.valid,
          "failed counter read fails closed");
    check(!timer_poll_start(&clock), "unavailable clock cannot start");
    fake_counter_available = true;
}

static void test_dns_answer(void) {
    /* Independent DNS wire fixtures: one A/IN question, compressed owner. */
    const uint8_t direct[] = {
        0x12U, 0x34U, 0x81U, 0x80U, 0U, 1U, 0U, 1U, 0U, 0U, 0U, 0U,
        4U, 'E', 'c', 'H', 'o', 4U, 't', 'e', 's', 't', 0U, 0U, 1U, 0U, 1U,
        0xc0U, 12U, 0U, 1U, 0U, 1U, 0U, 0U, 0U, 60U, 0U, 4U, 192U, 0U, 2U, 80U
    };
    /* A for target.test precedes CNAME echo.test -> target.test. */
    const uint8_t alias[] = {
        0x12U, 0x34U, 0x81U, 0x80U, 0U, 1U, 0U, 2U, 0U, 0U, 0U, 0U,
        4U, 'e', 'c', 'h', 'o', 4U, 't', 'e', 's', 't', 0U, 0U, 1U, 0U, 1U,
        6U, 't', 'a', 'r', 'g', 'e', 't', 0xc0U, 17U,
        0U, 1U, 0U, 1U, 0U, 0U, 0U, 60U, 0U, 4U, 192U, 0U, 2U, 80U,
        0xc0U, 12U, 0U, 5U, 0U, 1U, 0U, 0U, 0U, 60U, 0U, 2U, 0xc0U, 27U
    };
    uint8_t mutated[sizeof(alias)] = {0};
    uint32_t address = 0U;
    size_t i;
    check(net_dns_parse_answer(direct, sizeof(direct), 0x1234U,
                               "echo.test", 9U, &address) &&
          (address == 0xc0000250U), "DNS direct A and case-insensitive question");
    address = 0U;
    check(!net_dns_parse_answer(direct, sizeof(direct), 0x1234U,
                                "other.test", 10U, &address) && (address == 0U),
          "DNS unrelated question rejected without result");
    check(!net_dns_parse_answer(direct, sizeof(direct), 0x1235U,
                                "echo.test", 9U, &address), "DNS wrong transaction rejected");
    for (i = 0U; i < sizeof(direct); ++i) {
        mutated[i] = direct[i];
    }
    mutated[28] = 17U; /* Owner points to test, not echo.test. */
    check(!net_dns_parse_answer(mutated, sizeof(direct), 0x1234U,
                                "echo.test", 9U, &address), "DNS unrelated owner rejected");
    mutated[28] = 12U;
    mutated[7] = 2U; /* Missing second answer must not be hidden by first A. */
    check(!net_dns_parse_answer(mutated, sizeof(direct), 0x1234U,
                                "echo.test", 9U, &address), "DNS truncated following record rejected");
    address = 0U;
    check(net_dns_parse_answer(alias, sizeof(alias), 0x1234U,
                               "echo.test", 9U, &address) &&
          (address == 0xc0000250U), "DNS bounded out-of-order CNAME resolves matching A");
    for (i = 0U; i < sizeof(alias); ++i) {
        mutated[i] = alias[i];
    }
    mutated[sizeof(alias) - 1U] = 12U;
    address = 0U;
    check(!net_dns_parse_answer(mutated, sizeof(alias), 0x1234U,
                                "echo.test", 9U, &address) && (address == 0U),
          "DNS self-referential CNAME rejected");
    mutated[sizeof(alias) - 1U] = (uint8_t)(sizeof(alias) - 2U);
    check(!net_dns_parse_answer(mutated, sizeof(alias), 0x1234U,
                                "echo.test", 9U, &address), "DNS looping compression rejected");
}

int main(void) {
    uint32_t ip = 0U;
    const uint8_t iphdr[20] = {
        0x45U, 0U, 0U, 20U, 0U, 0U, 0U, 0U, 64U, 1U,
        0x7cU, 0xe7U, 0x7fU, 0U, 0U, 1U, 0x7fU, 0U, 0U, 1U
    };
    uint8_t dns[32] = {0};
    size_t consumed = 0U;

    check(net_parse_ipv4_literal("1.1.1.1", 7U, &ip) &&
          (ip == 0x01010101U), "ipv4 simple");
    check(net_parse_ipv4_literal("255.255.255.255", 15U, &ip) &&
          (ip == 0xffffffffU), "ipv4 max");
    check(!net_parse_ipv4_literal("256.1.1.1", 9U, &ip), "ipv4 overflow");
    check(!net_parse_ipv4_literal("1..1.1", 6U, &ip),
          "ipv4 empty octet");
    check(net_checksum(iphdr, sizeof(iphdr)) == 0U, "ipv4 checksum");

    dns[0] = 3U;
    dns[1] = 'w';
    dns[2] = 'w';
    dns[3] = 'w';
    dns[4] = 0U;
    check(net_dns_skip_name(dns, sizeof(dns), 0U, &consumed) &&
          (consumed == 5U), "dns plain name");
    dns[8] = 0xc0U;
    dns[9] = 0U;
    check(net_dns_skip_name(dns, sizeof(dns), 8U, &consumed) &&
          (consumed == 2U), "dns pointer");
    dns[12] = 0xc0U;
    dns[13] = 12U;
    check(!net_dns_skip_name(dns, sizeof(dns), 12U, &consumed),
          "dns pointer loop rejected");
    dns[16] = 64U;
    check(!net_dns_skip_name(dns, sizeof(dns), 16U, &consumed),
          "dns oversized label rejected");
    check(!net_dns_skip_name(dns, 1U, 1U, &consumed),
          "dns offset bounds");

    {
        struct boring_net_udp_exchange request = {0};
        size_t received = 99U;
        check(net_udp_exchange("192.0.2.80", 10U, &request, &received)
              == NET_RESULT_INVALID_HOST, "UDP ABI rejects invalid version");
        request.abi_version = BORING_NET_UDP_ABI_VERSION;
        request.port = 9000U;
        request.tx_length = BORING_NET_UDP_MAX + 1U;
        check(net_udp_exchange("192.0.2.80", 10U, &request, &received)
              == NET_RESULT_INVALID_HOST, "UDP oversized transmit rejected");
        request.tx_length = 1U;
        request.rx_capacity = BORING_NET_UDP_MAX + 1U;
        check(net_udp_exchange("192.0.2.80", 10U, &request, &received)
              == NET_RESULT_INVALID_HOST, "UDP oversized receive rejected");
        request.rx_capacity = BORING_NET_UDP_MAX;
        request.reserved = 1U;
        check(net_udp_exchange("192.0.2.80", 10U, &request, &received)
              == NET_RESULT_INVALID_HOST, "UDP reserved field rejected");
        request.reserved = 0U;
        check(net_udp_exchange("192.0.2.80", 10U, &request, &received)
              == NET_RESULT_NO_DEVICE && received == 0U, "UDP missing NIC returns error");
    }
    {
        struct boring_net_tcp_probe request = {0};
        size_t received = 99U;
        check(net_tcp_probe("192.0.2.80", 10U, &request, &received)
              == NET_RESULT_INVALID_HOST && received == 0U, "TCP invalid ABI");
        request.abi_version = BORING_NET_TCP_PROBE_ABI_VERSION;
        request.port = 9100U;
        request.reserved = 1U;
        check(net_tcp_probe("192.0.2.80", 10U, &request, &received)
              == NET_RESULT_INVALID_HOST, "TCP reserved field");
        request.reserved = 0U;
        check(net_tcp_probe("192.0.2.80", 10U, &request, &received)
              == NET_RESULT_NO_DEVICE && received == 0U, "TCP absent NIC");
    }
    test_dns_answer();
    test_polled_clock();

    if (failures != 0U) {
        return EXIT_FAILURE;
    }
    (void)puts("net-host-test: PASS");
    return EXIT_SUCCESS;
}

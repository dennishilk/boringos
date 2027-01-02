#include <boring/tcp_rx.h>

#define IPV4_MIN 20U
#define TCP_MIN 20U
#define IPV4_MTU 1500U

static uint16_t be16(const uint8_t *p) {
    return (uint16_t)(((uint16_t)p[0] << 8U) | p[1]);
}
static uint32_t be32(const uint8_t *p) {
    return ((uint32_t)be16(p) << 16U) | be16(p + 2U);
}
static uint32_t sum_bytes(uint32_t sum, const uint8_t *p, size_t n) {
    while (n >= 2U) {
        sum += be16(p);
        p += 2U;
        n -= 2U;
    }
    if (n != 0U) { sum += (uint32_t)p[0] << 8U; }
    return sum;
}
static bool valid_sum(uint32_t sum) {
    while ((sum >> 16U) != 0U) { sum = (sum & 0xffffU) + (sum >> 16U); }
    return sum == 0xffffU;
}

/* EOL/NOP are single bytes. Other options carry a length including kind
 * and length bytes. Understand framing only; do not negotiate extensions. */
static bool options_valid(const uint8_t *p, size_t n) {
    while (n != 0U) {
        size_t used;
        if (*p == 0U) {
            /* TCP padding after EOL is zero. */
            while (n != 0U) { if (*p++ != 0U) { return false; } --n; }
            return true;
        }
        if (*p == 1U) { used = 1U; }
        else {
            if (n < 2U || p[1] < 2U || p[1] > n) { return false; }
            used = p[1];
        }
        p += used;
        n -= used;
    }
    return true;
}

bool tcp_parse_ipv4(const uint8_t *packet, size_t length, struct tcp_segment *out) {
    size_t ihl, total, n, offset;
    const uint8_t *tcp;
    uint32_t sum;
    struct tcp_segment parsed;
    if (packet == NULL || out == NULL || length < IPV4_MIN + TCP_MIN ||
        (packet[0] >> 4U) != 4U || packet[9] != 6U) { return false; }
    ihl = (size_t)(packet[0] & 15U) * 4U;
    total = be16(packet + 2U);
    /* Reserved flag, MF and fragment offset all rejected. DF is fine. */
    if (ihl < IPV4_MIN || total < ihl + TCP_MIN || total > length ||
        total > IPV4_MTU || (be16(packet + 6U) & 0xbfffU) != 0U ||
        !valid_sum(sum_bytes(0U, packet, ihl))) { return false; }
    tcp = packet + ihl;
    n = total - ihl;
    offset = (size_t)(tcp[12] >> 4U) * 4U;
    if (offset < TCP_MIN || offset > n || (tcp[12] & 15U) != 0U ||
        be16(tcp) == 0U || be16(tcp + 2U) == 0U ||
        !options_valid(tcp + TCP_MIN, offset - TCP_MIN)) { return false; }
    sum = sum_bytes(6U + (uint32_t)n, packet + 12U, 8U);
    if (!valid_sum(sum_bytes(sum, tcp, n))) { return false; }
    parsed = (struct tcp_segment){
        .tuple = {be32(packet + 16U), be32(packet + 12U),
                  be16(tcp + 2U), be16(tcp)},
        .sequence = be32(tcp + 4U), .acknowledgement = be32(tcp + 8U),
        .window = be16(tcp + 14U), .flags = tcp[13],
        .payload = tcp + offset, .payload_length = n - offset
    };
    *out = parsed;
    return true;
}

static bool same_tuple(struct tcp_tuple a, struct tcp_tuple b) {
    return a.local_ip == b.local_ip && a.remote_ip == b.remote_ip &&
           a.local_port == b.local_port && a.remote_port == b.remote_port;
}

bool tcp_rx_begin(struct tcp_rx *rx, struct tcp_tuple tuple, uint32_t isn) {
    if (rx == NULL || tuple.local_ip == 0U || tuple.remote_ip == 0U ||
        tuple.local_ip == tuple.remote_ip || tuple.local_port == 0U ||
        tuple.remote_port == 0U) { return false; }
    rx->tuple = tuple;
    rx->state = TCP_RX_SYN_SENT;
    rx->send_next = isn + 1U;
    rx->receive_next = 0U;
    rx->head = 0U;
    rx->count = 0U;
    return true;
}

uint16_t tcp_rx_window(const struct tcp_rx *rx) {
    if (rx == NULL || rx->state != TCP_RX_ESTABLISHED || rx->count > TCP_RX_CAPACITY) {
        return 0U;
    }
    return (uint16_t)(TCP_RX_CAPACITY - rx->count);
}

enum tcp_rx_action tcp_rx_accept(struct tcp_rx *rx, const struct tcp_segment *seg) {
    size_t i;
    if (rx == NULL || seg == NULL || !same_tuple(rx->tuple, seg->tuple) ||
        seg->payload_length > (IPV4_MTU - IPV4_MIN - TCP_MIN) ||
        (seg->payload_length != 0U && seg->payload == NULL)) { return TCP_RX_IGNORE; }
    if (rx->state == TCP_RX_SYN_SENT) {
        if (seg->acknowledgement != rx->send_next || seg->payload_length != 0U) {
            return TCP_RX_IGNORE;
        }
        if (seg->flags == (TCP_RST | TCP_ACK)) {
            rx->state = TCP_RX_RESET;
            return TCP_RX_WAS_RESET;
        }
        if (seg->flags != (TCP_SYN | TCP_ACK)) { return TCP_RX_IGNORE; }
        rx->receive_next = seg->sequence + 1U;
        rx->state = TCP_RX_ESTABLISHED;
        return TCP_RX_SEND_ACK;
    }
    if (rx->state != TCP_RX_ESTABLISHED && rx->state != TCP_RX_PEER_FIN) {
        return TCP_RX_IGNORE;
    }
    /* A lost final handshake ACK can cause a replay of the original
     * SYN-ACK. Acknowledge it without changing state or sequence space.
     * Other synchronized SYNs are not accepted by this limited model. */
    if (rx->state == TCP_RX_ESTABLISHED && seg->flags == (TCP_SYN | TCP_ACK) &&
        seg->payload_length == 0U && seg->acknowledgement == rx->send_next &&
        seg->sequence + 1U == rx->receive_next) {
        return TCP_RX_SEND_ACK;
    }
    /* No local data in flight in this slice. Ignore non-exact ACKs,
     * unsupported extensions and other SYNs in synchronized states. */
    if (seg->flags == TCP_RST || seg->flags == (TCP_RST | TCP_ACK)) {
        if (seg->sequence != rx->receive_next || seg->payload_length != 0U) {
            return TCP_RX_IGNORE;
        }
        rx->state = TCP_RX_RESET;
        rx->head = rx->count = 0U;
        return TCP_RX_WAS_RESET;
    }
    if ((seg->flags & (uint8_t)~(TCP_ACK | TCP_FIN | TCP_PSH)) != 0U ||
        (seg->flags & TCP_ACK) == 0U || seg->acknowledgement != rx->send_next) {
        return TCP_RX_IGNORE;
    }
    if (seg->payload_length == 0U && (seg->flags & TCP_FIN) == 0U) {
        return TCP_RX_IGNORE; /* No ACK-of-ACK loop. */
    }
    /* Deliberately no reassembly or overlap trimming. Duplicate, future,
     * or overflowing segments elicit only the current cumulative ACK. */
    if (rx->state == TCP_RX_PEER_FIN || seg->sequence != rx->receive_next ||
        seg->payload_length > tcp_rx_window(rx)) { return TCP_RX_SEND_ACK; }
    /* FIN also consumes a byte of sequence space; accept only within
     * the offered window, including at a full receive buffer. */
    if ((seg->flags & TCP_FIN) != 0U && seg->payload_length == tcp_rx_window(rx)) {
        return TCP_RX_SEND_ACK;
    }
    for (i = 0U; i < seg->payload_length; ++i) {
        rx->bytes[(rx->head + rx->count + i) % TCP_RX_CAPACITY] = seg->payload[i];
    }
    rx->count += seg->payload_length;
    rx->receive_next += (uint32_t)seg->payload_length;
    if ((seg->flags & TCP_FIN) != 0U) {
        ++rx->receive_next;
        rx->state = TCP_RX_PEER_FIN;
    }
    return TCP_RX_SEND_ACK;
}

enum tcp_read_result tcp_rx_read(struct tcp_rx *rx, uint8_t *out, size_t capacity,
                                 size_t *received) {
    size_t i, n;
    if (received == NULL) { return TCP_READ_INVALID; }
    *received = 0U;
    if (rx == NULL || out == NULL || capacity == 0U) { return TCP_READ_INVALID; }
    if (rx->state == TCP_RX_RESET) { return TCP_READ_RESET; }
    if (rx->state != TCP_RX_ESTABLISHED && rx->state != TCP_RX_PEER_FIN) {
        return TCP_READ_INVALID;
    }
    if (rx->count == 0U) {
        return rx->state == TCP_RX_PEER_FIN ? TCP_READ_EOF : TCP_READ_WOULD_BLOCK;
    }
    n = capacity < rx->count ? capacity : rx->count;
    for (i = 0U; i < n; ++i) { out[i] = rx->bytes[(rx->head + i) % TCP_RX_CAPACITY]; }
    rx->head = (rx->head + n) % TCP_RX_CAPACITY;
    rx->count -= n;
    *received = n;
    return TCP_READ_DATA;
}

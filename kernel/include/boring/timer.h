#ifndef BORING_TIMER_H
#define BORING_TIMER_H

#include <stdbool.h>
#include <stdint.h>

#define X86_64_PIT_INPUT_FREQUENCY_HZ 1193182U

struct timer_stats {
    uint32_t input_frequency_hz;
    uint32_t requested_frequency_hz;
    uint16_t divisor;
    uint32_t effective_frequency_millihz;
};

/* Short, interrupt-independent polling intervals on the current single-CPU
 * PIC/PIT platform. The caller must sample within one PIT period and must
 * not allow concurrent accesses to the channel-0 latch (e.g. IRQ-masked
 * syscall polling). No reprogramming or IRQ delivery is required. */
struct timer_poll_clock {
    uint64_t elapsed_counts;
    uint32_t input_frequency_hz;
    uint32_t stalled_samples;
    uint16_t divisor;
    uint16_t previous_count;
    bool valid;
};

bool timer_init(uint32_t frequency_hz);
bool timer_get_stats(struct timer_stats *stats);
uint64_t timer_ticks(void);
bool timer_handle_irq(void);
bool timer_read_pit_count(uint16_t *count);
bool timer_poll_start(struct timer_poll_clock *clock);
/* Returns true also on an invalid/stalled clock; check clock->valid. */
bool timer_poll_expired(struct timer_poll_clock *clock, uint32_t milliseconds);
/* UINT32_MAX signals an invalid clock or out-of-range duration. */
uint32_t timer_poll_elapsed_ms(struct timer_poll_clock *clock);

#endif

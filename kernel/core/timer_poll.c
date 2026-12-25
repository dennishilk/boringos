#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include <boring/timer.h>

/* A stuck/missing counter must fail closed instead of spinning forever.
 * Normal PIT ticks advance every ~0.84 us; repeated equal samples are valid,
 * but a long run of unchanged reads is not a usable clock. */
#define TIMER_POLL_STALLED_SAMPLES 65536U

bool timer_poll_start(struct timer_poll_clock *clock) {
    struct timer_stats stats;
    uint16_t count;

    if (clock == NULL) {
        return false;
    }
    *clock = (struct timer_poll_clock){0};
    if (!timer_get_stats(&stats) || (stats.input_frequency_hz == 0U) ||
        (stats.divisor == 0U) || !timer_read_pit_count(&count) ||
        (count == 0U) || (count > stats.divisor)) {
        return false;
    }
    clock->input_frequency_hz = stats.input_frequency_hz;
    clock->divisor = stats.divisor;
    clock->previous_count = count;
    clock->valid = true;
    return true;
}

static bool timer_poll_sample(struct timer_poll_clock *clock) {
    uint16_t count;
    uint64_t delta;

    if ((clock == NULL) || !clock->valid) {
        return false;
    }
    if (!timer_read_pit_count(&count) || (count == 0U) ||
        (count > clock->divisor)) {
        clock->valid = false;
        return false;
    }
    /* Channel 0 is a down-counter in mode 2. Account for a single reload.
     * Callers must sample more often than one full programmed PIT period. */
    if (clock->previous_count >= count) {
        delta = (uint64_t)(clock->previous_count - count);
    } else {
        delta = (uint64_t)clock->previous_count +
            (uint64_t)(clock->divisor - count);
    }
    clock->previous_count = count;
    if (delta == 0ULL) {
        ++clock->stalled_samples;
        if (clock->stalled_samples >= TIMER_POLL_STALLED_SAMPLES) {
            clock->valid = false;
            return false;
        }
    } else {
        clock->stalled_samples = 0U;
    }
    if (clock->elapsed_counts > (UINT64_MAX - delta)) {
        clock->valid = false;
        return false;
    }
    clock->elapsed_counts += delta;
    return true;
}

bool timer_poll_expired(struct timer_poll_clock *clock, uint32_t milliseconds) {
    uint64_t target;

    /* Failure also terminates the polling loop; callers can inspect valid. */
    if (!timer_poll_sample(clock)) {
        return true;
    }
    /* Convert milliseconds to oscillator counts, rounding up. A product of
     * two uint32_t values plus 999 always fits uint64_t. */
    target = ((uint64_t)clock->input_frequency_hz * (uint64_t)milliseconds +
              999ULL) / 1000ULL;
    return clock->elapsed_counts >= target;
}

uint32_t timer_poll_elapsed_ms(struct timer_poll_clock *clock) {
    uint64_t milliseconds;

    if (!timer_poll_sample(clock) || (clock->input_frequency_hz == 0U) ||
        (clock->elapsed_counts > (UINT64_MAX / 1000ULL))) {
        return UINT32_MAX;
    }
    milliseconds = (clock->elapsed_counts * 1000ULL) /
        (uint64_t)clock->input_frequency_hz;
    return (milliseconds >= (uint64_t)UINT32_MAX) ?
        UINT32_MAX : (uint32_t)milliseconds;
}

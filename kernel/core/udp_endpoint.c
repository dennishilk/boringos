#include <boring/udp_endpoint.h>

struct queued_datagram {
    size_t length;
    uint8_t bytes[BORING_NET_UDP_MAX];
};
struct endpoint {
    bool active;
    uint32_t generation;
    struct udp_tuple tuple;
    size_t head, count;
    struct queued_datagram queue[UDP_QUEUE_DEPTH];
};
static struct endpoint endpoints[UDP_ENDPOINT_MAX];
static uint16_t next_port;

static struct endpoint *get_endpoint(struct udp_handle handle) {
    if (handle.slot >= UDP_ENDPOINT_MAX ||
        !endpoints[handle.slot].active ||
        endpoints[handle.slot].generation != handle.generation) {
        return NULL;
    }
    return &endpoints[handle.slot];
}

bool udp_endpoint_open(uint32_t local_ip, uint32_t remote_ip, uint16_t remote_port,
                       struct udp_handle *out) {
    size_t slot, attempt, i;
    uint16_t port = 0U;
    struct endpoint *endpoint;
    if (out == NULL || local_ip == 0U || remote_ip == 0U || remote_port == 0U) {
        return false;
    }
    for (slot = 0U; slot < UDP_ENDPOINT_MAX; ++slot) {
        if (!endpoints[slot].active) { break; }
    }
    if (slot == UDP_ENDPOINT_MAX) { return false; }
    /* At most UDP_ENDPOINT_MAX live ports can be occupied. */
    for (attempt = 0U; attempt <= UDP_ENDPOINT_MAX; ++attempt) {
        port = (uint16_t)(UDP_ENDPOINT_PORT_BASE + (next_port++ & UDP_ENDPOINT_PORT_MASK));
        for (i = 0U; i < UDP_ENDPOINT_MAX; ++i) {
            if (endpoints[i].active && endpoints[i].tuple.local_port == port) { break; }
        }
        if (i == UDP_ENDPOINT_MAX) { break; }
    }
    if (attempt > UDP_ENDPOINT_MAX) { return false; }
    endpoint = &endpoints[slot];
    if (++endpoint->generation == 0U) { ++endpoint->generation; }
    endpoint->tuple = (struct udp_tuple){local_ip, remote_ip, port, remote_port};
    endpoint->head = 0U;
    endpoint->count = 0U;
    endpoint->active = true;
    *out = (struct udp_handle){(uint32_t)slot, endpoint->generation};
    return true;
}

bool udp_endpoint_close(struct udp_handle handle) {
    struct endpoint *endpoint = get_endpoint(handle);
    if (endpoint == NULL) { return false; }
    endpoint->active = false;
    endpoint->head = endpoint->count = 0U;
    return true;
}

bool udp_endpoint_tuple(struct udp_handle handle, struct udp_tuple *out) {
    const struct endpoint *endpoint = get_endpoint(handle);
    if (endpoint == NULL || out == NULL) { return false; }
    *out = endpoint->tuple;
    return true;
}

bool udp_endpoint_dispatch(const struct udp_tuple *tuple, const uint8_t *bytes, size_t length) {
    size_t i, n;
    if (tuple == NULL || (bytes == NULL && length != 0U) || length > BORING_NET_UDP_MAX) {
        return false;
    }
    for (i = 0U; i < UDP_ENDPOINT_MAX; ++i) {
        struct endpoint *endpoint = &endpoints[i];
        struct queued_datagram *packet;
        if (!endpoint->active || endpoint->tuple.local_ip != tuple->local_ip ||
            endpoint->tuple.remote_ip != tuple->remote_ip ||
            endpoint->tuple.local_port != tuple->local_port ||
            endpoint->tuple.remote_port != tuple->remote_port) { continue; }
        if (endpoint->count == UDP_QUEUE_DEPTH) { return true; } /* drop newest */
        packet = &endpoint->queue[(endpoint->head + endpoint->count) % UDP_QUEUE_DEPTH];
        packet->length = length;
        for (n = 0U; n < length; ++n) { packet->bytes[n] = bytes[n]; }
        ++endpoint->count;
        return true;
    }
    return false;
}

enum udp_queue_result udp_endpoint_receive(struct udp_handle handle, uint8_t *bytes,
                                           size_t capacity, size_t *received) {
    struct endpoint *endpoint = get_endpoint(handle);
    const struct queued_datagram *packet;
    size_t i;
    if (endpoint == NULL || received == NULL || (bytes == NULL && capacity != 0U) ||
        capacity > BORING_NET_UDP_MAX) { return UDP_QUEUE_INVALID; }
    *received = 0U;
    if (endpoint->count == 0U) { return UDP_QUEUE_EMPTY; }
    packet = &endpoint->queue[endpoint->head];
    if (capacity < packet->length) { return UDP_QUEUE_SMALL; } /* preserve head */
    for (i = 0U; i < packet->length; ++i) { bytes[i] = packet->bytes[i]; }
    *received = packet->length;
    endpoint->head = (endpoint->head + 1U) % UDP_QUEUE_DEPTH;
    --endpoint->count;
    return UDP_QUEUE_OK;
}

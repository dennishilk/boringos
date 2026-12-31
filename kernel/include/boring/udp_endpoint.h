#ifndef BORING_UDP_ENDPOINT_H
#define BORING_UDP_ENDPOINT_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <boring/syscall_abi.h>

/* Internal, single-CPU interrupt-masked ownership; never expose handles to Ring 3. */
#define UDP_ENDPOINT_MAX 8U
#define UDP_QUEUE_DEPTH 4U
#define UDP_ENDPOINT_PORT_BASE 16384U
#define UDP_ENDPOINT_PORT_MASK 0x3fffU
struct udp_handle { uint32_t slot, generation; };
struct udp_tuple { uint32_t local_ip, remote_ip; uint16_t local_port, remote_port; };
enum udp_queue_result { UDP_QUEUE_OK, UDP_QUEUE_EMPTY, UDP_QUEUE_SMALL, UDP_QUEUE_INVALID };

bool udp_endpoint_open(uint32_t local_ip, uint32_t remote_ip, uint16_t remote_port,
                       struct udp_handle *out);
bool udp_endpoint_close(struct udp_handle handle);
bool udp_endpoint_tuple(struct udp_handle handle, struct udp_tuple *out);
/* true means the input belongs to an endpoint, including drop-on-full. */
bool udp_endpoint_dispatch(const struct udp_tuple *tuple, const uint8_t *bytes, size_t length);
enum udp_queue_result udp_endpoint_receive(struct udp_handle handle, uint8_t *bytes,
                                           size_t capacity, size_t *received);
#endif

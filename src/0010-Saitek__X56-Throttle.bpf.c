// SPDX-License-Identifier: GPL-2.0-only
/*
 * HID-BPF fix for the Saitek/Logitech X-56 throttle: repairs corrupted reports
 * (ghost button presses and axis jumps) before any application sees them.
 * The rule itself is explained in x56_repair.h.
 */
#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>
#include "x56_repair.h"

#ifndef EINVAL
#define EINVAL 22
#endif
#define CLOCK_MONOTONIC 1

/* From drivers/hid/bpf/progs/hid_bpf.h and hid_bpf_helpers.h (Linux kernel) */
struct hid_bpf_probe_args {
	unsigned int hid;
	unsigned int rdesc_size;
	unsigned char rdesc[4096];
	int retval;
};

extern __u8 *hid_bpf_get_data(struct hid_bpf_ctx *ctx, unsigned int offset,
			      const size_t __sz) __ksym;
extern struct hid_bpf_ctx *hid_bpf_allocate_context(unsigned int hid_id) __ksym;
extern void hid_bpf_release_context(struct hid_bpf_ctx *ctx) __ksym;
extern int hid_bpf_input_report(struct hid_bpf_ctx *ctx, enum hid_report_type type,
				__u8 *data, size_t buf__sz) __ksym;

extern int bpf_wq_init(struct bpf_wq *wq, void *p__map, unsigned int flags) __ksym;
extern int bpf_wq_start(struct bpf_wq *wq, unsigned int flags) __ksym;
/* Linux 7.0 renamed this one: use whichever exists */
extern int bpf_wq_set_callback___new(struct bpf_wq *wq,
				     int (*cb)(void *map, int *key, void *value),
				     unsigned int flags) __weak __ksym;
extern int bpf_wq_set_callback_impl(struct bpf_wq *wq,
				    int (*cb)(void *map, int *key, void *value),
				    unsigned int flags, void *aux__ign) __weak __ksym;

/* Target device: USB, 0738:a221 */
union {
	struct {
		__uint(name, 0);
		__uint(bus, 0x03);
		__uint(group, 0x0001);
		__uint(vid, 0x0738);
		__uint(pid, 0xA221);
	} _entry1;
} _device_ids SEC(".hid_bpf_config");

struct x56_state state;

/*
 * A doubtful press waits for the next report. If none comes, the timer sends it
 * anyway: timer -> workqueue (allowed to sleep) -> hid_bpf_input_report(), which
 * comes back through x56_fix_event() below with a non-zero source.
 */
struct x56_wait {
	struct bpf_timer timer;
	struct bpf_wq wq;
	__u32 hid;
};

struct {
	__uint(type, BPF_MAP_TYPE_ARRAY);
	__uint(max_entries, 1);
	__type(key, __u32);
	__type(value, struct x56_wait);
} x56_waits SEC(".maps");

static int x56_send(void *map, int *key, void *value)
{
	struct x56_wait *w = value;
	__u8 data[X56_REPORT_SIZE] = { 0 };	/* filled in by x56_fix_event() */
	struct hid_bpf_ctx *ctx;

	if (!state.wait)
		return 0;
	ctx = hid_bpf_allocate_context(w->hid);
	if (!ctx)
		return 0;
	hid_bpf_input_report(ctx, HID_INPUT_REPORT, data, sizeof(data));
	hid_bpf_release_context(ctx);
	return 0;
}

static int x56_timeout(void *map, int *key, struct x56_wait *w)
{
	bpf_wq_start(&w->wq, 0);
	return 0;
}

static __always_inline int x56_start_timer(struct hid_bpf_ctx *hctx)
{
	struct x56_wait *w;
	__u32 key = 0;

	w = bpf_map_lookup_elem(&x56_waits, &key);
	if (!w)
		return -EINVAL;
	w->hid = hctx->hid->id;
	return bpf_timer_start(&w->timer, X56_WAIT_NS, 0);
}

SEC("struct_ops/hid_device_event")
int BPF_PROG(x56_fix_event, struct hid_bpf_ctx *hctx, enum hid_report_type type, __u64 source)
{
	__u64 now = bpf_ktime_get_ns();
	__u8 *data;
	int i;

	if (hctx->size != X56_REPORT_SIZE)
		return 0;

	data = hid_bpf_get_data(hctx, 0, X56_REPORT_SIZE);
	if (!data)
		return 0;

	if (source) {
		/* our own report, see x56_send() */
		x56_confirm(&state, now);
		for (i = 0; i < X56_REPORT_SIZE; i++)
			data[i] = state.good[i];
		return 0;
	}

	x56_repair(&state, data, now);
	if (state.wait && x56_start_timer(hctx)) {
		/* no timer: never keep a press forever, send it now */
		state.timer = 0;
		x56_confirm(&state, now + X56_WAIT_NS);
		for (i = 0; i < X56_REPORT_SIZE; i++)
			data[i] = state.good[i];
	}
	return 0;
}

SEC(".struct_ops.link")
struct hid_bpf_ops x56_throttle = {
	.hid_device_event = (void *)x56_fix_event,
};

static __always_inline int x56_init_timer(void)
{
	struct x56_wait *w;
	__u32 key = 0;
	int err;

	w = bpf_map_lookup_elem(&x56_waits, &key);
	if (!w)
		return -EINVAL;
	err = bpf_timer_init(&w->timer, &x56_waits, CLOCK_MONOTONIC);
	if (!err)
		err = bpf_timer_set_callback(&w->timer, x56_timeout);
	if (!err)
		err = bpf_wq_init(&w->wq, &x56_waits, 0);
	if (err)
		return err;
	if (bpf_ksym_exists(bpf_wq_set_callback___new))
		return bpf_wq_set_callback___new(&w->wq, x56_send, 0);
	if (bpf_ksym_exists(bpf_wq_set_callback_impl))
		return bpf_wq_set_callback_impl(&w->wq, x56_send, 0, NULL);
	return -EINVAL;
}

/* The throttle has several interfaces: only accept the joystick one. */
SEC("syscall")
int probe(struct hid_bpf_probe_args *ctx)
{
	ctx->retval = -EINVAL;

	if (ctx->rdesc_size == 69 &&
	    ctx->rdesc[0] == 0x05 && ctx->rdesc[1] == 0x01 &&	/* Generic Desktop */
	    ctx->rdesc[2] == 0x09 && ctx->rdesc[3] == 0x04 &&	/* Joystick */
	    ctx->rdesc[20] == 0x75 && ctx->rdesc[21] == 0x0a &&	/* 10-bit axes */
	    ctx->rdesc[38] == 0x95 && ctx->rdesc[39] == 0x24)	/* 36 buttons */
		ctx->retval = 0;

	/* without a timer, every lone press is accepted at once */
	if (!ctx->retval)
		state.timer = !x56_init_timer();

	return 0;
}

char _license[] SEC("license") = "GPL";

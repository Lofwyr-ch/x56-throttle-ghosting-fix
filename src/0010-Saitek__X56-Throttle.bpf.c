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

/* From drivers/hid/bpf/progs/hid_bpf.h and hid_bpf_helpers.h (Linux kernel) */
struct hid_bpf_probe_args {
	unsigned int hid;
	unsigned int rdesc_size;
	unsigned char rdesc[4096];
	int retval;
};

extern __u8 *hid_bpf_get_data(struct hid_bpf_ctx *ctx, unsigned int offset,
			      const size_t __sz) __ksym;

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

SEC("struct_ops/hid_device_event")
int BPF_PROG(x56_fix_event, struct hid_bpf_ctx *hctx)
{
	__u8 *data;

	if (hctx->size != X56_REPORT_SIZE)
		return 0;

	data = hid_bpf_get_data(hctx, 0, X56_REPORT_SIZE);
	if (!data)
		return 0;

	x56_repair(&state, data, bpf_ktime_get_ns());
	return 0;
}

SEC(".struct_ops.link")
struct hid_bpf_ops x56_throttle = {
	.hid_device_event = (void *)x56_fix_event,
};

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

	return 0;
}

char _license[] SEC("license") = "GPL";

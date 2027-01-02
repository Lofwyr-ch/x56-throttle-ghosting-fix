/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Repairs corrupted reports of the Saitek/Logitech X-56 throttle (0738:a221).
 *
 * The defect: now and then, one byte of the 13-byte report is replaced by a
 * copy of the left lever's low 8 bits, sampled slightly later than byte 0 of
 * that same report.
 *
 * The fix: a byte that changes AND looks like the left lever is held back. It
 * is accepted if it still differs in the next report. Buttons must differ in two
 * more reports: at 125 reports per second, two copies in a row on the same byte
 * would show up every hour or so.
 *
 * Report layout:
 *   byte 0, byte 1 bits 0-1           left lever, 10 bits
 *   byte 1 bits 2-7, byte 2 bits 0-3  right lever, 10 bits
 *   byte 2 bits 4-7                   buttons 1-4
 *   bytes 3 to 6                      buttons 5-36
 *   bytes 7 to 12                     8-bit axes
 *
 * No kernel dependency here: the tests build this file in user space.
 */
#ifndef X56_REPAIR_H
#define X56_REPAIR_H

#define X56_REPORT_SIZE     13
#define X56_PAUSE_NS        40000000ULL     /* 40 ms without a report: levers at rest */
#define X56_RESTART_MAX     32              /* impossible move right after a pause */
#define X56_SLOW            8               /* lever slow or stopped */
#define X56_LONE_JUMP       60              /* lone jump of byte 0 */
#define X56_RIGHT_DEV       16              /* right lever: accepted deviation */
#define X56_HALF_STEP       32              /* half a step of byte 2 */
#define X56_WAIT_NS         25000000ULL     /* 25 ms: longest wait for a doubtful press */
#define X56_FLOW_NS         12000000ULL     /* 12 ms: reports keep coming, one every 8 ms */
#define X56_START_MARGIN    12              /* first step of a lever that starts to move */
#define X56_WAIT_MARGIN     2               /* doubtful: this close to the left lever */
#define X56_RIGHT_SPEED_MAX 128             /* beyond this, ignore the right lever speed */
#define X56_LEFT_SPEED_MAX  160             /* same for the left lever */

struct x56_state {
	unsigned long long time;	/* time of the last report, in ns */
	unsigned char good[X56_REPORT_SIZE];	/* last repaired report */
	unsigned char ready;		/* 0 before the first report */
	unsigned short held;		/* bit i: byte i was held back last time */
	unsigned short held_twice;	/* bit i: and the time before too */
	int speed;			/* last move of the left lever, signed */
	int right_speed;		/* same for the right lever */
	unsigned char timer;		/* 1 if the caller calls x56_confirm() */
	unsigned char wait;		/* byte waiting for a confirmation, or 0 */
	unsigned char wait_value;	/* its value */
	unsigned int count;		/* counter, for information only */
};

static __attribute__((always_inline)) inline int x56_abs(int v)
{
	return v < 0 ? -v : v;
}

static __attribute__((always_inline)) inline int x56_left(const unsigned char *r)
{
	return r[0] | (r[1] & 0x03) << 8;
}

static __attribute__((always_inline)) inline int x56_right(const unsigned char *r)
{
	return r[1] >> 2 | (r[2] & 0x0f) << 6;
}

/* Can this byte come from the left lever, within its 0-1023 travel? */
static __attribute__((always_inline)) inline int
x56_looks_like_left(unsigned char v, int x, int tol)
{
	int d = (int)((v - x) & 0xff);

	if (d > 127)
		d -= 256;
	if (x56_abs(d) > tol)
		return 0;
	return x + d >= 0 && x + d <= 1023;
}

/*
 * A real press or release: a single button changes, and nothing else in the
 * report. The throttle only sends a report when something changes, so a copy
 * of the lever nearly always comes along with another change.
 * Returns the byte that changed, or 0.
 */
static __attribute__((always_inline)) inline int
x56_lone_press(const unsigned char *good, const unsigned char *r, unsigned short held)
{
	int i, byte = 0, bytes = 0;
	unsigned char d = 0, bit;

	for (i = 0; i < X56_REPORT_SIZE; i++) {
		bit = good[i] ^ r[i];
		/* an axis held back last time is not a new change */
		if (!bit || (i > 6 && (held & (1 << i))))
			continue;
		/* buttons: bytes 3 to 6, and bits 4-7 of byte 2 */
		if (i < 2 || i > 6 || (i == 2 && (bit & 0x0f)))
			return 0;
		d = bit;
		byte = i;
		bytes++;
	}
	return bytes == 1 && !(d & (d - 1)) ? byte : 0;
}

/* Repairs r in place. */
static __attribute__((always_inline)) inline void
x56_repair(struct x56_state *e, unsigned char *r, unsigned long long now)
{
	unsigned short held = 0, sure;
	unsigned char raw[X56_REPORT_SIZE];
	int i, x, step, prev, w, tol, tight, pause, margin, n = 0;
	int jump = 0, released, right, expected, dev, right_jumps, high_wrong, y, press;
	unsigned int diff;

	/* first report: nothing to compare it with */
	if (!e->ready) {
		for (i = 0; i < X56_REPORT_SIZE; i++)
			e->good[i] = r[i];
		e->ready = 1;
		e->wait = 0;
		e->held = 0;
		e->held_twice = 0;
		e->speed = 0;
		e->right_speed = 0;
		e->time = now;
		return;
	}
	pause = now - e->time >= X56_PAUSE_NS;
	/* bytes held back long enough: buttons twice, axes once */
	sure = (e->held & ~0x7c) | (e->held_twice & 0x7c);
	/*
	 * A lever that starts to move: the copy already holds its next position,
	 * which this report does not show yet. Only while reports keep coming:
	 * the next one is then near, so holding back a real press costs little.
	 */
	margin = now - e->time < X56_FLOW_NS ? X56_START_MARGIN : 0;
	e->wait = 0;
	for (i = 0; i < X56_REPORT_SIZE; i++)
		raw[i] = r[i];

	/* After a pause the old speed no longer counts: a moving lever sends a
	 * report every 8 ms.
	 */
	prev = pause ? 0 : e->speed;
	released = e->held & 1;

	/*
	 * Another, very rare defect: the left lever, slow or stopped, jumps on
	 * its own for one report. Hold byte 0 for one report, and only if bytes
	 * 1 to 6 did not change.
	 */
	step = (int)((r[0] - e->good[0]) & 0xff);
	if (step > 127)
		step -= 256;
	if (!(e->held & 1) && x56_abs(prev) <= X56_SLOW &&
	    x56_abs(step) > X56_LONE_JUMP) {
		jump = 1;
		for (i = 1; i < 7; i++)
			if (r[i] != e->good[i])
				jump = 0;
		if (jump)
			r[0] = e->good[0];
	}

	/*
	 * Lever move read from byte 0, which wraps every 256. Take the value
	 * closest to the previous move. Do not rely on byte 1: it may be wrong.
	 */
	step = (int)((r[0] - e->good[0]) & 0xff);
	if (step > 127)
		step -= 256;
	if (step - prev > 128)
		step -= 256;
	else if (prev - step > 128)
		step += 256;
	x = x56_left(e->good) + step;
	/*
	 * After byte 0 was held back, the move spans two reports and may exceed
	 * 127: if it is large, read the full position again.
	 */
	if (x < 0 || x > 1023 || (released && x56_abs(step) > X56_RESTART_MAX)) {
		x = x56_left(r);
		step = x - x56_left(e->good);
	}

	/*
	 * Tolerance grows with the lever speed. With the lever at rest, a copy
	 * equals byte 0, or is very close if the lever starts to move.
	 */
	w = x56_abs(step) > x56_abs(prev) ? x56_abs(step) : x56_abs(prev);
	tight = w ? 2 + 2 * w : 0;
	tol = tight;
	if (tol < margin)
		tol = margin;
	/* an impossible speed must not be used for the next report */
	e->speed = x56_abs(step) > X56_LEFT_SPEED_MAX ? 0 : (released ? step >> 1 : step);
	e->time = now;

	/*
	 * Bytes 1 and 2: high bits of the left lever, right lever and buttons
	 * 1-4. The right lever must keep following its own motion; a doubtful
	 * byte is rebuilt from that motion, not replaced by the old one.
	 */
	right = x56_right(e->good);
	expected = right + (pause ? 0 : e->right_speed);
	if (expected < 0)
		expected = 0;
	if (expected > 1023)
		expected = 1023;
	/* a full-speed reversal deviates by twice the speed */
	dev = X56_RIGHT_DEV + (pause ? 0 : 2 * x56_abs(e->right_speed));
	right_jumps = x56_abs(x56_right(r) - expected) > dev;
	/* closest possible position if only byte 1 can be trusted */
	y = ((r[1] >> 2) - expected) & 63;
	if (y > 31)
		y -= 64;
	y += expected;
	if (y < 0)
		y += 64;
	if (y > 1023)
		y -= 64;
	high_wrong = x56_left(r) != x;

	press = x56_lone_press(e->good, r, e->held);
	/*
	 * Nearly always is not always: with the lever resting at 1, 2, 4 or 8, a
	 * copy can come alone and look exactly like a press. A copy is gone in
	 * the next report, a press is not. So wait for the next reports; if none
	 * comes, x56_confirm() lets the press through.
	 */
	if (e->timer && press >= 2 && press <= 6 && !(sure & (1 << press)) &&
	    x56_looks_like_left(r[press], x, margin ? margin : X56_WAIT_MARGIN)) {
		e->wait = press;
		e->wait_value = r[press];
		r[press] = e->good[press];
		held |= 1 << press;
		e->count++;
	}
	if (!press && r[2] != e->good[2] &&
	    ((((r[2] ^ e->good[2]) & 0xf0) && !(sure & 4) &&
	      x56_looks_like_left(r[2], x, tol)) ||
	     /* buttons unchanged: rare case, wider threshold for the right lever */
	     (!((r[2] ^ e->good[2]) & 0xf0) && !(e->held & 4) &&
	      x56_looks_like_left(r[2], x, tight) &&
	      !high_wrong && x56_abs(y - expected) <= dev &&
	      x56_abs(x56_right(r) - expected) > X56_HALF_STEP + dev))) {
		r[2] = (e->good[2] & 0xf0) | ((y >> 6) & 0x0f);
		held |= 4;
		n++;
	} else if (!(e->held & 2) && r[1] != e->good[1] &&
		   (high_wrong || right_jumps) && x56_looks_like_left(r[1], x, tol)) {
		/* only byte 2 can be trusted: closest value within its range of 64 */
		y = (r[2] & 0x0f) << 6;
		if (expected > y)
			y = expected > y + 63 ? y + 63 : expected;
		r[1] = ((y & 0x3f) << 2) | ((x >> 8) & 0x03);
		held |= 2;
		n++;
	}

	/*
	 * Torn sample: old byte 0 with new bits 8-9. The left lever seems to jump
	 * by 256. Keep the continuous position, for one report at most.
	 */
	if (!((e->held | held) & 2) && x56_left(r) != x) {
		r[1] = (r[1] & 0xfc) | ((x >> 8) & 0x03);
		held |= 2;
	}

	for (i = 3; i < X56_REPORT_SIZE; i++) {
		if (press || r[i] == e->good[i] || (sure & (1 << i)))
			continue;
		/*
		 * Axes: the left lever may flicker by one unit between two reports.
		 * Buttons keep a zero tolerance in a quiet throttle, otherwise a
		 * short press could be lost.
		 */
		if (!x56_looks_like_left(r[i], x, i > 6 && !tol ? 2 : tol))
			continue;
		r[i] = e->good[i];
		held |= 1 << i;
		n++;
	}

	/*
	 * The defect nearly always hits one byte per report. If several bytes
	 * look wrong after a pause, the remembered state is stale. Same thing if
	 * the lever seems to have jumped while it was at rest.
	 */
	if (pause && (n > 1 || w > X56_RESTART_MAX)) {
		jump = 0;
		for (i = 0; i < X56_REPORT_SIZE; i++)
			r[i] = raw[i];
		held = 0;
		e->speed = 0;
		e->right_speed = 0;
	} else {
		e->count += n;
	}

	if (jump)
		held |= 1;

	step = x56_right(r) - right;
	e->right_speed = x56_abs(step) > X56_RIGHT_SPEED_MAX ? 0 : step;
	for (i = 0; i < X56_REPORT_SIZE; i++)
		e->good[i] = r[i];
	e->held_twice = e->held & held;
	e->held = held;

	/*
	 * A press can also coincide with another change, and be the last report
	 * before a silence: the timer covers that one too. Not if several buttons
	 * changed at once, nobody does that. Buttons 1-4 share byte 2 with the
	 * right lever: only their bits count.
	 */
	diff = (raw[3] ^ r[3]) | (raw[4] ^ r[4]) << 8 | (raw[5] ^ r[5]) << 16 |
	       (unsigned int)(raw[6] ^ r[6]) << 24;
	i = (raw[2] ^ r[2]) & 0xf0;
	if (e->timer && !e->wait && i && !diff && !(i & (i - 1))) {
		e->wait_value = e->good[2] ^ i;
		e->wait = 2;
	} else if (e->timer && !e->wait && !i && diff && !(diff & (diff - 1))) {
		i = diff >> 24 ? 6 : diff >> 16 ? 5 : diff >> 8 ? 4 : 3;
		e->wait_value = e->good[i] ^ (diff >> (8 * (i - 3)));
		e->wait = i;
	}
}

/*
 * No report came after a doubtful press: it is real. To be called X56_WAIT_NS
 * after x56_repair() if e->wait is set. The report to send is then in e->good.
 */
static __attribute__((always_inline)) inline void
x56_confirm(struct x56_state *e, unsigned long long now)
{
	unsigned char i = e->wait;

	/* a newer report came in between, with its own timer */
	if (i < 2 || i > 6 || now - e->time < X56_WAIT_NS - 5000000ULL)
		return;
	e->good[i] = e->wait_value;
	e->held &= ~(1 << i);
	e->held_twice &= ~(1 << i);
	e->wait = 0;
}

#endif

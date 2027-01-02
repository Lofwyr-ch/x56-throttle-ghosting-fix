/* SPDX-License-Identifier: GPL-2.0-only
 *
 * Tests x56_repair.h in user space, on synthetic reports. Run: make test
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "x56_repair.h"

#define MS 1000000ULL

static int failures;

static void check(int ok, const char *what, long a, long b)
{
	printf("%-4s %-62s %ld / %ld\n", ok ? "ok" : "FAIL", what, a, b);
	failures += !ok;
}

/* buttons: bit 0 is button 1 */
static void make(unsigned char *r, int left, int right, unsigned long long buttons)
{
	unsigned long long v = left | (unsigned long long)right << 10 | buttons << 20;
	static const unsigned char axes[6] = { 137, 128, 130, 127, 33, 0 };

	for (int i = 0; i < 7; i++)
		r[i] = v >> (8 * i);
	memcpy(r + 7, axes, 6);
}

static double rnd(void)
{
	return rand() / (RAND_MAX + 1.0);
}

static double sweep(double x, int *dir, double speed)
{
	x += *dir * speed;
	if (x < 0 || x > 1023) {
		*dir = -*dir;
		x = x < 0 ? 0 : 1023;
	}
	return x;
}

/* Levers sweeping, 1 % corrupted reports, some torn samples */
static void test_motion(int linked, double speed)
{
	struct x56_state s = { .timer = 1 };
	double left = 500, right = linked ? 500 : 300;
	int dl = 1, dr = 1;
	long n = 300000, bad = 0, ghosts = 0, wl = 0, wr = 0;
	char what[80];

	srand(7);
	for (long k = 0; k < n; k++) {
		double v = speed * (.6 + .8 * rnd());
		double nl = sweep(left, &dl, v);
		double nr = linked ? nl : sweep(right, &dr, speed * (.6 + .8 * rnd()));
		unsigned char r[13], good[13];

		make(r, left, right, 1ULL << 33);
		memcpy(good, r, 13);
		if (k > 2 && rnd() < .01) {
			int i = 1 + rand() % 12;

			r[i] = (int)(left + (nl - left) * (.2 + .65 * rnd())) & 255;
			bad += r[i] != good[i];
		} else if (k > 2 && ((int)left >> 8) != ((int)nl >> 8) && rnd() < .3) {
			r[1] = (r[1] & 0xfc) | (int)nl >> 8;	/* torn sample */
		}
		x56_repair(&s, r, 1000 * MS + k * 8 * MS);
		for (int i = 2; i < 7; i++)
			ghosts += ((r[i] ^ good[i]) & (i == 2 ? 0xf0 : 0xff)) != 0;
		wl += abs(x56_left(r) - (int)left) > 2 * speed + 4;
		wr += abs(x56_right(r) - (int)right) > 2 * speed + 4;
		left = nl;
		right = nr;
	}
	snprintf(what, sizeof(what), "%s levers, speed %.0f: ghosts left / corrupted reports", linked ? "linked" : "separate", speed);
	check(ghosts * 100 < bad, what, ghosts, bad);
	snprintf(what, sizeof(what), "%s levers, speed %.0f: wrong left / right positions", linked ? "linked" : "separate", speed);
	check(wl * 2000 < n && wr * 2000 < n, what, wl, wr);
}

/* One report, then silence for gap: like the kernel, with its timer. Is button b down? */
static int step(struct x56_state *s, unsigned char *r, unsigned long long *t,
		unsigned long long gap, int b)
{
	x56_repair(s, r, *t);
	if (s->wait && gap > X56_WAIT_NS)
		x56_confirm(s, *t + X56_WAIT_NS);
	*t += gap;
	return s->good[(b + 20) / 8] >> ((b + 20) % 8) & 1;
}

/*
 * A short press must never be lost, wherever the left lever rests: seen within
 * 25 ms, whether the throttle goes silent or keeps sending reports.
 */
static void test_presses(int timer)
{
	long lost = 0, total = 0;

	for (int busy = 0; busy < 2; busy++)
		for (int left = 0; left < 1024; left++)
			for (int b = 0; b < 32; b++) {
				struct x56_state s = { .timer = timer };
				unsigned long long base = 1ULL << 33, t = 1000 * MS;
				unsigned char r[13];
				int seen = 0, stuck = 1;

				for (int k = 0; k < 4; k++) {
					make(r, left, 1023, base);
					r[10] += k & 1;
					step(&s, r, &t, k < 3 || busy ? 16 * MS : 500 * MS, b);
				}
				for (int k = 0; k < (busy ? 3 : 1); k++) {
					make(r, left, 1023, base | 1ULL << b);
					r[10] += !(k & 1);
					seen |= step(&s, r, &t, busy ? 16 * MS : 120 * MS, b);
				}
				for (int k = 0; k < (busy ? 3 : 1); k++) {
					make(r, left, 1023, base);
					r[10] += !(k & 1);
					stuck &= step(&s, r, &t, busy ? 16 * MS : 120 * MS, b);
				}
				lost += !seen || stuck;
				total++;
			}
	check(!lost, timer ? "levers at rest: lost or stuck presses / presses" :
	      "same without a timer", lost, total);
}

/*
 * Left lever at rest near its stop, an axis flickering: a copy can come alone in
 * a report. Seen in game: button 13 pressed for 8 and 16 ms, lever at 1.
 */
static void test_lone_ghosts(void)
{
	long shown = 0, total = 0;

	for (int left = 1; left <= 8; left *= 2)
		for (int i = 3; i < 6; i++)
			for (int gap = 8; gap <= 24; gap += 8) {
				struct x56_state s = { .timer = 1 };
				unsigned long long t = 1000 * MS;
				unsigned char r[13];

				for (int k = 0; k < 8; k++) {
					make(r, left, 1023, 1ULL << 33);
					r[10] += k & (k < 4);
					if (k == 5)
						r[i] = left;
					step(&s, r, &t, gap * MS, 0);
					shown += s.good[i] != 0;
				}
				total++;
			}
	check(!shown, "lever at 1, 2, 4 or 8: lone ghosts shown / ghosts", shown, total);
}

/* A press or a release in the same report as an axis change, then silence */
static void test_mixed_presses(void)
{
	long lost = 0, total = 0;

	for (int release = 0; release < 2; release++)
		for (int left = 0; left < 1024; left++)
			for (int b = 0; b < 32; b++) {
				struct x56_state s = { .timer = 1 };
				unsigned long long t = 1000 * MS, base = 1ULL << 33;
				unsigned char r[13];

				for (int k = 0; k < 6; k++) {
					make(r, left, 1023, release ? base | 1ULL << b : base);
					r[11] += k & 1;
					step(&s, r, &t, 16 * MS, b);
				}
				make(r, left, 1023, release ? base : base | 1ULL << b);
				lost += step(&s, r, &t, 150 * MS, b) == release;
				total++;
			}
	check(!lost, "press or release along with an axis change: lost / total", lost, total);
}

/*
 * Both levers at rest, then moving off: the copy already holds the next position
 * of the left lever. Seen in game with continuous reports.
 */
static void test_starting_lever(void)
{
	long shown = 0, total = 0;

	for (int left = 36; left < 988; left++)
		for (int d = -12; d <= 12; d++)
			for (int i = 2; i < 7; i++) {
				struct x56_state s = { .timer = 1 };
				unsigned long long t = 1000 * MS;
				unsigned char r[13], clean[7];

				for (int k = 0; k < 9; k++) {
					int pos = left + (k > 5 ? d * (k - 5) : 0);

					make(r, pos, pos, 1ULL << 33);
					for (int j = 0; j < 7; j++)
						clean[j] = r[j];
					if (k == 5)
						r[i] = left + d;
					x56_repair(&s, r, t);
					t += 8 * MS;
					for (int j = 3; j < 7; j++)
						shown += r[j] != clean[j];
					shown += (r[2] ^ clean[2]) >> 4 != 0;
				}
				total++;
			}
	check(!shown, "levers moving off: ghosts shown / ghosts", shown, total);
}

/* Sequence seen on a real throttle: 259 sent as 3 (torn). It used to oscillate. */
static void test_torn(void)
{
	static const int path[] = { 307, 298, 278, 268, 259, 241, 225, 216, 200, 191, 183, 167 };
	struct x56_state s = { .timer = 1 };
	int wrong = 0;

	for (int k = 0; k < 12; k++) {
		unsigned char r[13];

		make(r, path[k], path[k], 0);
		if (path[k] == 259)
			r[1] &= 0xfc;
		x56_repair(&s, r, 1000 * MS + k * 8 * MS);
		wrong += x56_left(r) != path[k];
	}
	check(!wrong, "torn sample across 256: wrong positions / reports", wrong, 12);
}

/* The left lever at rest jumps alone to 144 for one report */
static void test_lone_jump(void)
{
	struct x56_state s = { .timer = 1 };
	int wrong = 0;

	for (int k = 0; k < 6; k++) {
		unsigned char r[13];

		make(r, k == 3 ? 144 : 11, 0, 0);
		x56_repair(&s, r, 1000 * MS + k * 100 * MS);
		wrong += x56_left(r) != 11;
	}
	check(!wrong, "lone jump of the left lever: wrong positions / reports", wrong, 6);
}

int main(void)
{
	static const double speeds[] = { 3, 10, 20 };

	for (int linked = 0; linked < 2; linked++)
		for (int k = 0; k < 3; k++)
			test_motion(linked, speeds[k]);
	test_presses(1);
	test_presses(0);
	test_mixed_presses();
	test_lone_ghosts();
	test_starting_lever();
	test_torn();
	test_lone_jump();
	printf("%s\n", failures ? "SOME TESTS FAILED" : "all tests passed");
	return failures != 0;
}

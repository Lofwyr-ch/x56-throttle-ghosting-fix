/* SPDX-License-Identifier: GPL-2.0-only
 *
 * Runs a capture (stdin) through x56_repair.h and writes the repaired one (stdout).
 */
#include <stdio.h>
#include <string.h>
#include "x56_repair.h"

int main(void)
{
	struct x56_state s = { 0 };
	char line[1024];

	while (fgets(line, sizeof(line), stdin)) {
		unsigned char r[X56_REPORT_SIZE];
		char phase[128], hex[2 * X56_REPORT_SIZE + 1];
		double t;
		int i, ok;

		ok = line[0] != '#' && sscanf(line, "%127[^;];%lf;%26[0-9a-f]", phase, &t, hex) == 3 &&
		     strlen(hex) == 2 * X56_REPORT_SIZE;
		if (!ok) {
			fputs(line, stdout);	/* header */
			continue;
		}
		for (i = 0; i < X56_REPORT_SIZE; i++) {
			unsigned int v;

			sscanf(hex + 2 * i, "%2x", &v);
			r[i] = v;
		}
		x56_repair(&s, r, (unsigned long long)((t + 1) * 1e9));
		printf("%s;%.4f;", phase, t);
		for (i = 0; i < X56_REPORT_SIZE; i++)
			printf("%02x", r[i]);
		putchar('\n');
	}
	return 0;
}

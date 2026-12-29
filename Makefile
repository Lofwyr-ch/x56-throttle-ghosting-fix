# SPDX-License-Identifier: GPL-2.0-only
# Needs clang, llvm-strip, bpftool and the libbpf headers.
NAME := 0010-Saitek__X56-Throttle.bpf
CLANG ?= clang
STRIP ?= llvm-strip
BPFTOOL ?= bpftool
VMLINUX ?= /sys/kernel/btf/vmlinux

all: build/$(NAME).o

build/vmlinux.h:
	mkdir -p build
	$(BPFTOOL) btf dump file $(VMLINUX) format c > $@

build/$(NAME).o: src/$(NAME).c src/x56_repair.h build/vmlinux.h
	$(CLANG) -g -O2 --target=bpf -D__TARGET_ARCH_x86 -Wall -Werror \
		-fms-extensions -Wno-microsoft-anon-tag -Wno-missing-declarations \
		$(EXTRA_CFLAGS) -Ibuild -Isrc -c $< -o $@
	$(STRIP) -g $@

# The rule, tested in user space (no throttle needed)
test:
	mkdir -p build
	$(CC) -O2 -Wall -Wextra -Werror -Isrc tests/test_repair.c -o build/test_repair
	./build/test_repair
	$(CC) -O2 -Wall -Wextra -Werror -Isrc tests/replay.c -o build/replay
	python3 tests/test_tool.py

# Run a capture through the fix: make replay IN=captures/throttle1-fast-raw.csv OUT=repaired.csv
replay:
	mkdir -p build
	$(CC) -O2 -Wall -Wextra -Isrc tests/replay.c -o build/replay
	./build/replay < $(IN) > $(OUT)

clean:
	rm -rf build

.PHONY: all test replay clean

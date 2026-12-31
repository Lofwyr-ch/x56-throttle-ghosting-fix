# SPDX-License-Identifier: GPL-2.0-only
obj-m := hid-x56-throttle.o

KVER ?= $(shell uname -r)
KDIR ?= /lib/modules/$(KVER)/build
# a kernel built with clang (CachyOS, for example) needs its modules built with clang
LLVM_ARG := $(if $(shell grep -s '^CONFIG_CC_IS_CLANG=y' $(KDIR)/.config),LLVM=1)

all:
	$(MAKE) -C $(KDIR) M=$(CURDIR) $(LLVM_ARG) modules

clean:
	$(MAKE) -C $(KDIR) M=$(CURDIR) clean

.PHONY: all clean

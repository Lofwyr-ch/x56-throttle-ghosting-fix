// SPDX-License-Identifier: GPL-2.0-only
/*
 * Makes the Saitek/Logitech X-56 throttle (0738:a221) report continuously.
 *
 * By default the throttle only sends a report when something changes. When a
 * report is corrupted and nothing moves after it, the ghost press stays there
 * until the next change. With a non-zero HID idle rate, the throttle sends its
 * state every 8 ms, so the next report corrects the ghost.
 *
 * SET_IDLE is a standard HID request. It is not stored in the throttle: the
 * kernel resets it to 0 each time the throttle is plugged in.
 *
 * This driver does nothing else. The reports are repaired by the HID-BPF
 * program in ../src.
 */
#include <linux/hid.h>
#include <linux/module.h>

#ifndef X56_VENDOR
#define X56_VENDOR	0x0738
#define X56_PRODUCT	0xa221
#define X56_RDESC_SIZE	69	/* the joystick interface, not the other one */
#endif

#define X56_IDLE_8MS	2	/* unit: 4 ms */

static void x56_report_continuously(struct hid_device *hdev)
{
	if (hdev->dev_rsize == X56_RDESC_SIZE)
		hid_hw_idle(hdev, 0, X56_IDLE_8MS, HID_REQ_SET_IDLE);
}

static int x56_probe(struct hid_device *hdev, const struct hid_device_id *id)
{
	int ret;

	ret = hid_parse(hdev);
	if (ret)
		return ret;

	ret = hid_hw_start(hdev, HID_CONNECT_DEFAULT);
	if (ret)
		return ret;

	x56_report_continuously(hdev);
	if (hdev->dev_rsize == X56_RDESC_SIZE)
		hid_info(hdev, "continuous reports requested\n");
	return 0;
}

/* The idle rate is lost when the throttle loses power or is reset */
static int __maybe_unused x56_resume(struct hid_device *hdev)
{
	x56_report_continuously(hdev);
	return 0;
}

static const struct hid_device_id x56_devices[] = {
	{ HID_USB_DEVICE(X56_VENDOR, X56_PRODUCT) },
	{ }
};
MODULE_DEVICE_TABLE(hid, x56_devices);

static struct hid_driver x56_driver = {
	.name = "x56-throttle",
	.id_table = x56_devices,
	.probe = x56_probe,
#ifdef CONFIG_PM
	.resume = x56_resume,
	.reset_resume = x56_resume,
#endif
};
module_hid_driver(x56_driver);

MODULE_DESCRIPTION("Continuous reports for the Saitek/Logitech X-56 throttle");
MODULE_LICENSE("GPL");

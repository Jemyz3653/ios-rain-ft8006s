import struct
import unittest

from prepare_rain_dualboot import CMDLINE_OFFSET, CMDLINE_SIZE, PAGE, retarget


PAYLOAD = 2 * PAGE
ARGS = PAYLOAD + CMDLINE_OFFSET
ARG_END = ARGS + CMDLINE_SIZE


def boot_image(cmdline=b"rd=ufsroot0 rootrw=1 ufsrw=1 sweetlog=1 raintouch=2 gpu=1 metal=1"):
    image = bytearray(4 * PAGE)
    image[:8] = b"ANDROID!"
    struct.pack_into("<I", image, 8, 2 * PAGE)
    struct.pack_into("<I", image, 20, 1584)
    struct.pack_into("<I", image, 40, 4)
    struct.pack_into("<8sII", image, PAYLOAD, b"SWEETXNU", 1, 1)
    struct.pack_into("<QQ", image, PAYLOAD + 0x20, 1024, 16)
    image[ARGS:ARGS + len(cmdline)] = cmdline
    return bytes(image)


def options(image):
    return image[ARGS:ARG_END].split(b"\0", 1)[0].split()


class DualBootProbeTest(unittest.TestCase):
    def test_only_the_boot_arguments_change(self):
        original = boot_image()
        probe = retarget(original)
        self.assertEqual(probe[:ARGS], original[:ARGS])
        self.assertEqual(probe[ARG_END:], original[ARG_END:])
        self.assertEqual(
            options(probe),
            b"raintouch=2 gpu=1 metal=1 rd=ufsroot0 ufsroot=iosroot ufsrw=0 rootrw=0 sweetlog=0".split(),
        )

    def test_replaces_existing_root_and_audio_options(self):
        original = boot_image(
            b"rd=ufsroot0 ufsroot=userdata ufsroot=wrong ufsrw=1 ufsrw=1 adsp=0"
        )
        self.assertEqual(
            options(retarget(original, audio=True)),
            b"rd=ufsroot0 ufsroot=iosroot ufsrw=0 rootrw=0 sweetlog=0 adsp=1".split(),
        )

    def test_speaker_chime_uses_read_only_cust(self):
        original = boot_image(b"rd=ufsroot0 ufsroot=userdata adsp_tone=10 adsp_vol=0")
        self.assertEqual(
            options(retarget(original, speaker_test=True)),
            b"rd=ufsroot0 ufsroot=cust ufsrw=0 rootrw=0 sweetlog=0 adsp=1 adsp_tone=2 adsp_vol=-18".split(),
        )

    def test_writes_are_only_enabled_for_iosroot(self):
        image = boot_image(b"rd=ufsroot0 ufsroot=userdata sweetlog=1")
        self.assertEqual(
            options(retarget(image, writable=True)),
            b"rd=ufsroot0 ufsroot=iosroot ufsrw=1 rootrw=1 sweetlog=0".split(),
        )
        with self.assertRaisesRegex(ValueError, "must remain read-only"):
            retarget(image, writable=True, speaker_test=True)

    def test_refuses_unexpected_root_device(self):
        with self.assertRaisesRegex(ValueError, "original ufsroot0"):
            retarget(boot_image(b"rd=md0"))

    def test_refuses_argument_overflow(self):
        with self.assertRaisesRegex(ValueError, "do not fit"):
            retarget(boot_image(b"rd=ufsroot0 flag=" + b"x" * 570))

    def test_refuses_duplicate_payload(self):
        image = bytearray(boot_image())
        struct.pack_into("<I", image, 8, 3 * PAGE)
        image[3 * PAGE:3 * PAGE + 8] = b"SWEETXNU"
        with self.assertRaisesRegex(ValueError, "expected one"):
            retarget(bytes(image))

    def test_refuses_signed_image(self):
        image = bytearray(boot_image())
        struct.pack_into("<I", image, 1580, 4096)
        with self.assertRaisesRegex(ValueError, "unsigned"):
            retarget(bytes(image))

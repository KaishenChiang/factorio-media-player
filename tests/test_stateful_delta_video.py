"""Pure encoder and reference-decoder regressions for sparse RGB444 video."""
import unittest

import numpy as np

from factorio_av.converter_profile import RESOLUTIONS
from factorio_av.stateful_delta_video import (
    decode_patch_words,
    held_rgb444,
    packed_patches,
)


def rgb444_words(values):
    values = np.asarray(values, dtype=np.int32)
    return (values[..., 0] << 8) | (values[..., 1] << 4) | values[..., 2]


def unpack_patch(words, frame, height, width):
    values = np.asarray(words[frame // 2], dtype=np.int32)
    return ((values >> (13 * (frame % 2))) & 8191).reshape(height, width)


def reconstruct_seek(words, target, height, width, keyframe_interval):
    """Apply the stored writes from the preceding keyframe through target."""
    keyframe = target // keyframe_interval * keyframe_interval
    state = np.ones((height, width), dtype=np.int32)
    for frame in range(keyframe, target + 1):
        patch = unpack_patch(words, frame, height, width)
        state = np.where(patch > 0, patch, state)
    return state - 1


class StatefulDeltaEncoderTests(unittest.TestCase):
    def test_all_frames_round_trip_with_decreasing_values_and_black(self):
        # Decreasing colors need replacement writes, including an explicit
        # positive write for black. A zero field always means retain state.
        levels = np.array([
            [15, 15, 15], [8, 4, 2], [0, 0, 0], [0, 0, 0],
            [1, 0, 0], [0, 0, 0], [15, 15, 15], [0, 0, 0],
        ], dtype=np.uint8).reshape(8, 1, 1, 3)
        source = levels * 17
        words, held = packed_patches(source, deadband=0, keyframe_interval=60)
        decoded = decode_patch_words(words, len(source), 1, 1)
        np.testing.assert_array_equal(decoded, rgb444_words(levels))
        np.testing.assert_array_equal(held, levels)
        self.assertTrue(np.any(np.diff(decoded[:, 0, 0]) < 0))
        self.assertTrue(np.all(words >= 0))
        self.assertLessEqual(int(words.max()), (4096 << 13) | 4096)
        self.assertEqual(int(unpack_patch(words, 0, 1, 1)[0, 0]), 4096)
        self.assertEqual(int(unpack_patch(words, 2, 1, 1)[0, 0]), 1)
        self.assertEqual(int(unpack_patch(words, 3, 1, 1)[0, 0]), 0)
        self.assertEqual(int(unpack_patch(words, 5, 1, 1)[0, 0]), 1)

    def test_keyframe_boundaries_write_every_pixel_even_if_unchanged(self):
        for interval in (3, 30, 60):
            with self.subTest(interval=interval):
                source = np.zeros((2 * interval + 2, 2, 3, 3), np.uint8)
                source[:, :, 1] = [17, 34, 51]
                source[:, :, 2] = 255
                words, held = packed_patches(
                    source, deadband=1, keyframe_interval=interval)
                expected = rgb444_words(held)
                for frame in range(len(source)):
                    patch = unpack_patch(words, frame, 2, 3)
                    if frame % interval == 0:
                        np.testing.assert_array_equal(patch, expected[frame] + 1)
                        self.assertTrue(np.all(patch > 0))
                    else:
                        self.assertTrue(np.all(patch == 0))
                np.testing.assert_array_equal(
                    decode_patch_words(words, len(source), 2, 3), expected)

    def test_odd_frame_counts_leave_unused_high_field_zero(self):
        rng = np.random.default_rng(142)
        for frame_count in (1, 3, 5, 61):
            with self.subTest(frame_count=frame_count):
                source = rng.integers(0, 256, (frame_count, 2, 3, 3), np.uint8)
                words, held = packed_patches(source, keyframe_interval=3)
                self.assertEqual(words.shape, ((frame_count + 1) // 2, 6))
                self.assertTrue(np.all((words[-1] >> 13) == 0))
                np.testing.assert_array_equal(
                    decode_patch_words(words, frame_count, 2, 3),
                    rgb444_words(held))

    def test_temporal_hold_compares_with_last_displayed_value(self):
        levels = np.repeat(np.arange(8, dtype=np.uint8)[:, None], 3, axis=1)
        source = (levels * 17).reshape(8, 1, 1, 3)
        held = held_rgb444(source, deadband=1, keyframe_interval=60)
        expected = np.repeat(np.array([0, 0, 2, 2, 4, 4, 6, 6])[:, None], 3, axis=1)
        np.testing.assert_array_equal(held[:, 0, 0], expected)
        self.assertTrue(np.all(np.abs(held - levels.reshape(8, 1, 1, 3)) <= 1))

    def test_hold_updates_whole_rgb_triplet_when_one_channel_crosses_bound(self):
        levels = np.array([[0, 0, 0], [1, 1, 1], [2, 1, 0]], np.uint8)
        source = (levels * 17).reshape(3, 1, 1, 3)
        held = held_rgb444(source, deadband=1, keyframe_interval=60)
        np.testing.assert_array_equal(held[:, 0, 0], [[0, 0, 0], [0, 0, 0], [2, 1, 0]])

    def test_deadband_error_is_bounded_and_keyframes_reset_to_current_input(self):
        rng = np.random.default_rng(462)
        source = rng.integers(0, 256, (137, 4, 5, 3), np.uint8)
        original = source.copy()
        quantized = ((source.astype(np.int32) + 8) // 17).clip(0, 15)
        for deadband in (0, 1, 2):
            with self.subTest(deadband=deadband):
                held = held_rgb444(source, deadband=deadband, keyframe_interval=30)
                self.assertTrue(np.all(np.abs(held - quantized) <= deadband))
                np.testing.assert_array_equal(held[::30], quantized[::30])
                self.assertLessEqual(
                    int(np.abs(held * 17 - source.astype(np.int32)).max()),
                    deadband * 17 + 8)
        np.testing.assert_array_equal(source, original)

    def test_zero_deadband_exactly_preserves_all_rgb444_frames(self):
        rng = np.random.default_rng(118)
        source = rng.integers(0, 256, (65, 3, 7, 3), np.uint8)
        words, held = packed_patches(source, deadband=0, keyframe_interval=17)
        quantized = ((source.astype(np.int32) + 8) // 17).clip(0, 15)
        np.testing.assert_array_equal(held, quantized)
        np.testing.assert_array_equal(
            decode_patch_words(words, len(source), 3, 7),
            rgb444_words(quantized))

    def test_encoder_supports_all_three_product_resolutions(self):
        rng = np.random.default_rng(54)
        for resolution, (width, height) in RESOLUTIONS.items():
            with self.subTest(resolution=resolution):
                source = rng.integers(0, 256, (5, height, width, 3), np.uint8)
                words, held = packed_patches(source, keyframe_interval=3)
                self.assertEqual(words.shape, (3, height * width))
                np.testing.assert_array_equal(
                    decode_patch_words(words, len(source), height, width),
                    rgb444_words(held))

    def test_arbitrary_seek_reconstructs_identical_state_from_preceding_keyframe(self):
        rng = np.random.default_rng(991)
        # Small random walks exercise held shades alongside unrelated cuts.
        walk = np.cumsum(rng.integers(-1, 2, (133, 3, 4, 3)), axis=0)
        source = ((walk + 7).clip(0, 15) * 17).astype(np.uint8)
        source[29] = 0
        source[30] = 255
        source[60] = 0
        source[61] = 0
        for interval in (3, 30, 60):
            for deadband in (0, 1):
                with self.subTest(interval=interval, deadband=deadband):
                    words, held = packed_patches(
                        source, deadband=deadband, keyframe_interval=interval)
                    sequential = decode_patch_words(words, len(source), 3, 4)
                    np.testing.assert_array_equal(sequential, rgb444_words(held))
                    for target in range(len(source)):
                        np.testing.assert_array_equal(
                            reconstruct_seek(words, target, 3, 4, interval),
                            sequential[target])


if __name__ == '__main__':
    unittest.main()

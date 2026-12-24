# SPDX-License-Identifier: GPL-3.0-or-later
"""Run every tests/blender/test_*.py inside Blender.

    python tests/blender/run_blender_tests.py                       (bpy as a module)
    blender -b --factory-startup --python tests/blender/run_blender_tests.py

Registers the add-on, runs the tests with unittest, unregisters, and exits
0 on success or 1 on any failure or when no tests were found.
"""
import os
import sys
import traceback
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))


def main():
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    if HERE not in sys.path:
        sys.path.insert(0, HERE)

    import om3d_atlas

    om3d_atlas.register()
    try:
        loader = unittest.TestLoader()
        if os.environ.get("OM3D_TEST_K"):  # only tests whose name holds this text
            loader.testNamePatterns = ["*%s*" % os.environ["OM3D_TEST_K"]]
        suite = loader.discover(HERE, pattern=os.environ.get("OM3D_TEST_PATTERN", "test_*.py"),
                                top_level_dir=HERE)
        count = suite.countTestCases()
        if count == 0:
            print("No Blender tests were discovered", file=sys.stderr)
            return 1
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.wasSuccessful() else 1
    finally:
        om3d_atlas.unregister()


if __name__ == "__main__":
    try:
        code = main()
    except BaseException:
        traceback.print_exc()
        code = 1
    sys.exit(code)

# SPDX-License-Identifier: GPL-3.0-or-later
"""A texture smaller than its padding must not stop Pack."""
from scenes import BLUE, RED, SceneCase, material, plane, shown, texture


class SmallTextures(SceneCase):
    def check(self, size, inset):
        self.state.inset = inset
        button = plane("Button", material("Button", D=self.image("Button_D", RED, size=size)))
        body = plane("Body", material("Body", D=self.image("Body_D", BLUE, size=256)), x=2)
        self.pack()
        for obj, colour in ((button, RED), (body, BLUE)):
            node = texture(obj.material_slots[0].material, "D")
            for uv in ((0.01, 0.01), (0.5, 0.5), (0.99, 0.99)):
                self.assertColour(shown(obj, node, *uv), colour)

    def test_16_px_at_the_default_padding(self):
        self.check(16, 8)

    def test_1_px(self):
        self.check(1, 8)

    def test_64_px_at_the_largest_padding(self):
        self.check(64, 64)

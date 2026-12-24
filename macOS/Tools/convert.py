"""Export VERO's original networks to fixed-shape, FP16 Core ML programs."""
import argparse
import sys
from pathlib import Path

import coremltools as ct
import numpy as np
import torch
from torch import nn

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from archs import RRDBNet, UNetRes

# Margins are discarded after inference, so all tiles share a static (H, W) shape.
# Inner effective tile for all conv models is 640x360 (exact 3x3 = 9 tiles on 1080p).
SPECS = {
    "anime": ("RealESRGAN_x4plus_anime_6B.pth", 3, 392, 672),
    "animevideo": ("realesr-animevideov3.pth", 3, 392, 672),
    "general": ("RealESRGAN_x4plus.pth", 3, 392, 672),
    "light": ("RealESRGAN_x2plus.pth", 12, 212, 352),
    "clean": ("drunet_color.pth", 4, 424, 704),
    "quick": ("realesr-general-x4v3.pth", 3, 392, 672),
    "photo": ("scunet_color_real_psnr.pth", 3, 192, 192),
}


class SRVGG(nn.Module):
    """Real-ESRGAN SRVGGNetCompact network, including the nearest residual."""
    def __init__(self, num_conv=32):
        super().__init__()
        layers = [nn.Conv2d(3, 64, 3, padding=1), nn.PReLU(64)]
        for _ in range(num_conv):
            layers.extend((nn.Conv2d(64, 64, 3, padding=1), nn.PReLU(64)))
        layers.append(nn.Conv2d(64, 48, 3, padding=1))
        self.body = nn.Sequential(*layers)

    def forward(self, x):
        return (nn.functional.pixel_shuffle(self.body(x), 4)
                + nn.functional.interpolate(x, scale_factor=4, mode="nearest"))


def network(name, path):
    if name == "clean":
        model = UNetRes()
    elif name == "photo":
        from archs_scunet import SCUNet
        model = SCUNet(input_resolution=192)
    elif name == "quick":
        model = SRVGG(num_conv=32)
    elif name == "animevideo":
        model = SRVGG(num_conv=16)
    else:
        model = RRDBNet(num_in_ch=SPECS[name][1], num_block=6 if name == "anime" else 23)
    state = torch.load(path, map_location="cpu", weights_only=True)
    model.load_state_dict(state.get("params_ema", state.get("params", state)), strict=True)
    return model.eval()


class FixedAttention(nn.Module):
    """Avoid six-dimensional tensors and bool slice mutation in Core ML."""
    def __init__(self, layer, side):
        super().__init__()
        self.qkv = layer.embedding_layer
        self.proj = layer.linear
        self.scale = layer.scale
        self.side = side
        self.shifted = layer.type != "W"
        self.register_buffer("bias", layer.relative_embedding().detach().unsqueeze(1))
        if self.shifted:
            mask = layer.generate_mask(side // 8, side // 8, 8, 4)
            self.register_buffer("mask", mask[0].float() * -10000)

    def forward(self, x):
        size, n = self.side, self.side // 8
        if self.shifted:
            x = torch.roll(x, shifts=(-4, -4), dims=(1, 2))
        windows = x.reshape(n, 8, n, 8, -1).permute(0, 2, 1, 3, 4).reshape(n*n, 64, -1)
        q, k, v = self.qkv(windows).reshape(n*n, 64, -1, 32).permute(2, 0, 1, 3).chunk(3)
        scores = torch.matmul(q, k.transpose(2, 3)) * self.scale + self.bias
        if self.shifted:
            scores = scores + self.mask
        features = torch.matmul(scores.softmax(-1), v).permute(1, 2, 0, 3)
        image = self.proj(features.reshape(n*n, 64, -1)).reshape(n, n, 8, 8, -1)
        image = image.permute(0, 2, 1, 3, 4).reshape(1, size, size, -1)
        return torch.roll(image, shifts=(4, 4), dims=(1, 2)) if self.shifted else image


def export(name, root):
    filename, channels, height, width = SPECS[name]
    print("Preparing", name, f"({width}x{height})", flush=True)
    net = network(name, root / "weights" / filename)
    torch.manual_seed(160)
    sample = torch.rand(1, channels, height, width)
    if name == "clean":
        sample[:, 3] = 15 / 255
    with torch.no_grad():
        reference = net(sample)
        if name == "photo":
            for stage, resolution in zip(("m_down1", "m_down2", "m_down3", "m_body",
                                          "m_up3", "m_up2", "m_up1"),
                                         (192, 96, 48, 24, 48, 96, 192)):
                for layer in getattr(net, stage):
                    if hasattr(layer, "trans_block"):
                        block = layer.trans_block
                        block.msa = FixedAttention(block.msa, resolution)
            torch.testing.assert_close(net(sample), reference, atol=1e-4, rtol=1e-4)
        traced = torch.jit.trace(net, sample, check_trace=False)
    # Retain reference tensors outside the app for numerical regression tests.
    sample.numpy().tofile(root / f"{name}.input")
    reference.numpy().tofile(root / f"{name}.reference")
    model = ct.convert(traced, inputs=[ct.TensorType(name="input", shape=sample.shape, dtype=np.float32)],
                       outputs=[ct.TensorType(name="result", dtype=np.float32)],
                       convert_to="mlprogram", minimum_deployment_target=ct.target.macOS13,
                       compute_precision=ct.precision.FLOAT16, skip_model_load=True)
    model.save(str(root / (name + ".mlpackage")))
    print("Exported", name, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("models", nargs="*")
    args = p.parse_args()
    torch.set_num_threads(3)
    for model in args.models or SPECS:
        export(model, args.root)

"""Convert official .pth checkpoints to single-file ONNX models (dev-time only)."""

import argparse
import sys
from pathlib import Path

import onnx
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from archs import RRDBNet, SRVGGNetCompact, UNetRes  # noqa: E402


def _state_dict(pth):
    state = torch.load(pth, map_location="cpu", weights_only=True)
    if isinstance(state, dict):
        if "params_ema" in state:
            return state["params_ema"]
        if "params" in state:
            return state["params"]
    return state


def convert(pth, out, type="rrdb", **kw):
    dynamic = {"input": {2: "h", 3: "w"}, "output": {2: "oh", 3: "ow"}}
    if type == "rrdb":
        model = RRDBNet(num_in_ch=kw.get("in_channels", 3), num_out_ch=3,
                        scale=kw.get("scale", 4), num_feat=64,
                        num_block=kw.get("blocks", 23), num_grow_ch=32)
        dummy = torch.zeros(1, kw.get("in_channels", 3), 64, 64)
    elif type == "srvgg":
        scale = kw.get("scale", 4)
        model = SRVGGNetCompact(
            num_in_ch=kw.get("in_channels", 3), num_out_ch=3,
            num_feat=64, num_conv=kw.get("convolution", 32),
            upscale=scale,
        )
        dummy = torch.zeros(1, kw.get("in_channels", 3), 64, 64)
    elif type == "unet":
        in_nc = kw.get("in_nc", 4)
        model = UNetRes(in_nc=in_nc, out_nc=kw.get("out_nc", 3))
        dummy = torch.zeros(1, in_nc, 64, 64)
    elif type == "scunet":
        from archs_scunet import SCUNet
        fixed = int(kw.get("fixed", 160))
        model = SCUNet(in_nc=kw.get("in_nc", 3), input_resolution=fixed)
        dummy = torch.zeros(1, kw.get("in_nc", 3), fixed, fixed)
        dynamic = None  # window-attention masks are baked at this size
    else:
        raise ValueError(f"unknown arch type: {type}")

    state = _state_dict(pth)
    model.load_state_dict(state, strict=True)
    model.eval()
    torch.onnx.export(
        model, dummy, out,
        input_names=["input"], output_names=["output"],
        dynamic_axes=dynamic,
        opset_version=17,
    )
    m = onnx.load(out, load_external_data=True)
    onnx.save_model(m, out, save_as_external_data=False)
    sidecar = Path(str(out) + ".data")
    if sidecar.exists():
        sidecar.unlink()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pth")
    ap.add_argument("out")
    ap.add_argument("--type", default="rrdb")
    ap.add_argument("--scale", type=int, default=4)
    ap.add_argument("--in-channels", type=int, default=3)
    ap.add_argument("--blocks", type=int, default=23)
    ap.add_argument("--convolution", type=int, default=32)
    ap.add_argument("--fixed", type=int, default=160)
    args = ap.parse_args()
    convert(args.pth, args.out, args.type,
            scale=args.scale, in_channels=args.in_channels, blocks=args.blocks,
            convolution=args.convolution, fixed=args.fixed)
    print("ok", Path(args.out).name)


if __name__ == "__main__":
    sys.exit(main())

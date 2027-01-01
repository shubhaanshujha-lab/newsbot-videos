"""परीक्षण: GitHub की मुफ़्त CPU मशीन पर अपने ओपन-सोर्स मॉडल से चित्र (बैकअप के लिए)। सिर्फ़ workflow_dispatch से।
A) SDXL-Turbo (diffusers, CPU)  B) FLUX.1-schnell GGUF (stable-diffusion.cpp) — समय और नमूने out/ में।"""
import os, sys, time, json, subprocess

PROMPTS = [
    ("farmer", "flat vector style editorial illustration, an Indian farmer in a green paddy field in Chhattisgarh at sunrise, "
               "simple shapes, warm colours, vertical frame, no text"),
    ("hospital", "realistic photo, exterior of a small Indian district government hospital building with an ambulance parked outside, "
                 "daylight, plain blank walls and signs, vertical frame"),
    ("school", "realistic photo, Indian village school classroom with children in uniforms sitting at desks, teacher at blackboard, "
               "blank blackboard, natural light, vertical frame"),
]
W, H = 576, 1024
os.makedirs("out", exist_ok=True)
res = {}

mode = sys.argv[1] if len(sys.argv) > 1 else "sdxl"
if mode == "sdxl":
    import torch
    from diffusers import AutoPipelineForText2Image
    torch.set_num_threads(os.cpu_count() or 4)
    t0 = time.time()
    pipe = AutoPipelineForText2Image.from_pretrained("stabilityai/sdxl-turbo", torch_dtype=torch.float32)
    res["sdxl_load_s"] = round(time.time() - t0, 1)
    for name, p in PROMPTS:
        for steps in (1, 4):
            t = time.time()
            im = pipe(prompt=p, num_inference_steps=steps, guidance_scale=0.0, width=W, height=H).images[0]
            res[f"sdxl_{name}_{steps}step_s"] = round(time.time() - t, 1)
            im.save(f"out/sdxl_{name}_{steps}step.jpg", quality=90)
            print(res, flush=True)
else:
    sd = sys.argv[2]
    for name, p in PROMPTS:
        t = time.time()
        cmd = [sd, "--diffusion-model", "m/flux1-schnell-Q4_0.gguf", "--vae", "m/ae.safetensors", "--clip_l", "m/clip_l.safetensors",
               "--t5xxl", "m/t5xxl-Q4_K_M.gguf", "-p", p, "--cfg-scale", "1.0", "--sampling-method", "euler", "--steps", "4",
               "-W", str(W), "-H", str(H), "-o", f"out/flux_{name}.png", "-t", str(os.cpu_count() or 4)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        res[f"flux_{name}_s"] = round(time.time() - t, 1)
        if r.returncode != 0:
            print(r.stdout[-1500:], r.stderr[-1500:])
        print(res, flush=True)
json.dump(res, open(f"out/times_{mode}.json", "w"), indent=1)

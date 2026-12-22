# README GIF: readme-shots.mjs가 만든 프레임(docs/images/frames/*.png)을 docs/images/demo.gif로 (Pillow, 노트북 가상환경 apart_venv에 있음)
# 실행: (저장소 루트에서) apart_venv\Scripts\python frontend\web\scripts\make_demo_gif.py
from pathlib import Path
from PIL import Image
root = Path(__file__).resolve().parents[3] / 'docs' / 'images'
frames = [Image.open(p).convert('RGB') for p in sorted((root / 'frames').glob('*.png'))]
w = 960
frames = [f.resize((w, round(f.height * w / f.width)), Image.LANCZOS).quantize(colors=128, method=Image.Quantize.MEDIANCUT) for f in frames]
frames[0].save(root / 'demo.gif', save_all=True, append_images=frames[1:], duration=[2200, 1400, 2200, 2200, 1800, 3000], loop=0, optimize=True)
print('demo.gif', round((root / 'demo.gif').stat().st_size / 1e6, 2), 'MB', len(frames), 'frames')

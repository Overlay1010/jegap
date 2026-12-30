# 13 딥러닝(TabM) 학습. torch가 든 별도 환경(work/dl_venv: torch 2.16 xpu · tabm 0.0.3 · rtdl_num_embeddings)에서, 저장소 맨 위에서 실행
# 한 번에 하나씩 학습하고 끝난다(그래픽 메모리 정리). 종료 코드 0 = 다시 실행, 9 = 모두 끝. 정답 = log(실제) - log(기준가)
import os

os.environ["OMP_NUM_THREADS"] = "2"
import warnings

warnings.filterwarnings("ignore")
import math, time, sys, numpy as np, torch
from torch._native import triton_utils

triton_utils.deregister_op_overrides()  # 컴파일러가 없는 PC: 기본 연산을 쓴다
import tabm, rtdl_num_embeddings as rne
from sklearn.preprocessing import QuantileTransformer

FULL = dict(np.load("work/exp13/data.npz"))
D = FULL
DEV = torch.device("xpu" if torch.xpu.is_available() else "cpu")
MM = lambda s: int(s[:4]) * 12 + int(s[5:]) - 1
DEF = dict(target="diff", k=32, d=512, blocks=3, drop=0.1, demb=16, bins=32, lr=2e-3, wd=3e-4, bs=1024, loss="mse")


def prep(tr):
    """변환은 학습 구간에서만 배운다. 분위수 변환, 결측 = 0 + 결측 표시."""
    X = D["X"]
    na = np.isnan(X)
    flag = na[tr].any(0)
    sd0 = np.nan_to_num(np.nanstd(X[tr], 0))
    X = X.astype("float32")
    rs = np.random.default_rng(0)
    noise = rs.normal(0, 1e-3, (tr.sum(), X.shape[1])).astype("float32") * sd0
    q = QuantileTransformer(n_quantiles=1000, output_distribution="normal", subsample=200_000, random_state=0).fit(np.where(np.isnan(X[tr]).all(0), 0, X[tr] + noise))
    Z = np.nan_to_num(q.transform(np.where(np.isnan(X[tr]).all(0), 0, X)).astype("float32"))
    sub = np.flatnonzero(tr)[np.random.default_rng(0).permutation(tr.sum())[:60000]]
    Z = Z[:, Z[sub].min(0) < Z[sub].max(0)]
    a = D["A"].copy()
    miss = np.isnan(a)
    ppm = np.median((D["y"] - D["area"])[tr])
    a[miss] = ppm + D["area"][miss]
    off = np.array([np.median((D["y"] - a)[tr & (D["kind"] == k)]) if (tr & (D["kind"] == k)).any() else 0 for k in range(5)])
    a = a + off[D["kind"]]
    la = ((a - a[tr].mean()) / a[tr].std()).astype("float32")
    return np.column_stack([Z, la]), na[:, flag].astype("float32"), a, sub


def run(cut, evals, cfg=None, epochs=15, seed=0, log=True, start="2021-07"):
    """cut 달까지 확정 거래로 학습 → evals 달 예측. 돌려줌: 회차마다의 예측 (n_epoch, n_eval)"""
    global D
    c = {**DEF, **(cfg or {})}
    torch.manual_seed(seed)
    z = (FULL["mi"] >= MM(start)) & ((FULL["mi"] <= MM(cut)) | ((FULL["mi"] >= MM(evals[0])) & (FULL["mi"] <= MM(evals[1]))))
    D = {k: v[z] for k, v in FULL.items()}
    where = np.flatnonzero(z)
    tr = (D["mi"] <= MM(cut)) & (D["mi"] >= MM(start))
    ev = (D["mi"] >= MM(evals[0])) & (D["mi"] <= MM(evals[1]))
    Z, fl, a, sub = prep(tr)
    base = a if c["target"] == "diff" else np.zeros_like(a)
    y = D["y"] - base
    mu, sd = y[tr].mean(), y[tr].std()
    n1 = Z.shape[1]
    Y = torch.as_tensor(((y - mu) / sd).astype("float32")).to(DEV)
    bins = rne.compute_bins(torch.as_tensor(Z[sub]), n_bins=c["bins"])
    N = torch.as_tensor(Z)  # 그래픽 메모리를 아끼려고 묶음마다 옮긴다 (2026-12-30, 계산은 같음)
    cats = torch.as_tensor(np.column_stack([D["C"], D["kind"], fl.astype("int64")]).astype("int8"))
    Net = lambda: tabm.TabM.make(
        n_num_features=n1,
        cat_cardinalities=[3, 3, 5] + [2] * fl.shape[1],
        d_out=1,
        num_embeddings=rne.PiecewiseLinearEmbeddings(bins, c["demb"], activation=False, version="B"),
        n_blocks=c["blocks"],
        d_block=c["d"],
        dropout=c["drop"],
        k=c["k"],
        arch_type=c.get("arch", "tabm"),
    )
    net = Net().to(DEV)
    opt = torch.optim.AdamW(net.parameters(), lr=c["lr"], weight_decay=c["wd"])
    it = torch.as_tensor(np.flatnonzero(tr)).to(DEV)
    ie = torch.as_tensor(np.flatnonzero(ev)).to(DEV)
    part = lambda b: (N[b.cpu()].to(DEV), cats[b.cpu()].to(DEV).long())
    steps = math.ceil(len(it) / c["bs"])
    tot = steps * epochs
    P = []
    n = 0
    st = time.time()
    bro = D["broker"][ev]
    ye = D["y"][ev]
    for ep in range(epochs):
        net.train()
        perm = it[torch.randperm(len(it), device=DEV)]
        for b in perm.split(c["bs"]):
            for g in opt.param_groups:
                g["lr"] = c["lr"] * min(1, (n + 1) / (steps / 2)) * (0.5 * (1 + math.cos(math.pi * n / tot)) if c.get("cos", True) else 1)
            e = net(*part(b)).squeeze(-1) - Y[b][:, None]
            loss = (e**2).mean() if c["loss"] == "mse" else e.abs().mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            n += 1
            if n % 20 == 0 and DEV.type == "xpu":
                torch.xpu.synchronize()
        net.eval()
        torch.xpu.empty_cache()
        with torch.no_grad():
            p = torch.cat([net(*part(b)).squeeze(-1).mean(1) for b in ie.split(2048)]).cpu().numpy() * sd + mu + base[ev]
        P.append(p)
        if log:
            print(
                f"  {ep + 1:2}회 MAPE {np.abs(np.exp(p - ye) - 1)[bro].mean() * 100:.3f} 치우침 {np.median((ye - p)[bro]) * 100:+.2f}% {time.time() - st:.0f}초",
                flush=True,
            )
    del net, opt, N, cats, Y
    torch.xpu.empty_cache()
    return np.array(P), where[ev]


if __name__ == "__main__":
    # 1) 설정 고르기: 2023년 두 구간만 (시드 0)
    G = {
        "기본(차이 · 제곱)": {},
        "정답=가격 그대로": dict(target="raw"),
        "절댓값 손실": dict(loss="l1"),
        "빠름(묶음 4096 · 임베딩 8)": dict(bs=4096, lr=4e-3, demb=8),
        "빠름 + 강한 규제": dict(bs=4096, lr=4e-3, demb=8, drop=0.3, wd=1e-2),
        "빠름 + 천천히": dict(bs=4096, lr=1e-3, demb=8),
        "빠름 + 작은 구조": dict(bs=4096, lr=4e-3, demb=8, arch="tabm-mini", d=256),
    }
    for nm, cut, ev in (("23하", "2023-05", ("2023-07", "2023-12")), ("23상", "2022-11", ("2023-01", "2023-06"))):
        for i, c in enumerate(G.values()):
            f = f"work/exp13/tune_{nm}_{i}.npy"
            if not os.path.exists(f):
                p, _ = run(cut, ev, c, epochs=12)
                np.save(f, p)
                sys.exit(0)
    # 2) 평가: 2024 ~ 2025 반기 4개 × 시드 3개, 앞 한 달은 보정 B의 잔차로만 쓴다
    for seed in (0, 1, 2):
        for nm, cut, ev in (
            ("24상", "2023-11", ("2023-12", "2024-06")),
            ("24하", "2024-05", ("2024-06", "2024-12")),
            ("25상", "2024-11", ("2024-12", "2025-06")),
            ("25하", "2025-05", ("2025-06", "2025-12")),
        ):
            f = f"work/exp13/tabm_{nm}_{seed}.npy"
            if not os.path.exists(f):
                p, i = run(cut, ev, {}, epochs=12, seed=seed, log=False)
                np.save(f, p[-1])
                np.save(f"work/exp13/ix_{nm}.npy", i)
                sys.exit(0)
    sys.exit(9)

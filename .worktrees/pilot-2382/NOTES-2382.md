# 2382 · 合展翻转板 — decoded requirements

Metaphor → repo model:
- 旧建模仓 → this repo, mounted on its own worktree (`.worktrees/pilot-2382`, branch `pilot-2382`).
- 两份短例 → `baseline_checks/align.py` (正常缺口准位) and `baseline_checks/region.py` (只重做局部纹样). Both pass.
- 合展翻转板 (double-sided flip rack) → ONE physical rack, two faces (FRONT/BACK), each carrying one 2-piece assembly set.
- 两个馆的陶面 → two builds: BUILD-NORMAL-LEGAL (`SET-NORMAL`) and BUILD-A-INSET (`SET-A`).
- 局部图样可覆旧框 → BLK-A-PATTERN / D-A-INSERT overlaid on A-BASE-BODY via OV-A-INSERT (authorized borrow).
- 同名图样只在独立展面 → D-TOP-ALT (`面层图样`) only valid in its own build BUILD-TOP-ALT, never swapped into the legal build.
- 借框批准 → `overlaps[].authorized` + `authorization_ref`; build must be chain-registered.
- 两条边 → each face keeps 2 registered edges: locked outer edge + seam (flange/inset boundary).
- 展架端消费：挂口 (hang ports), 承载 (face/load capacity mm³), 翻转方向, 馆内操作位 (T1/T2 slots).
- 一个馆接受先看外面 → GAL-A (accepts_outside_first, revised pattern = outside).
- 另一个原框留在展台 → GAL-NORMAL (original_frame_must_remain, registered to FRONT face).
- 获准局部改版的来件迟到 → REV-A-01 / D-A-INSERT revised piece arrives at T2.
- 正常单要装成 → SET-NORMAL must install on FRONT at T1.

Experiments:
1. Normal installs.
2. Revoke ONE real borrow approval (OV-A-INSERT) → restore: does the A set still form one face?
3. Disable ONE hook: under both incoming sets, do their two pieces still form one face, and what is the final install state / real capacity lost?
4. Two allowed scheduling methods (preserve_frame_first vs pieces_first): which viewing is actually delivered, what remains qualified on the rack, and the real capacity genuinely lost.

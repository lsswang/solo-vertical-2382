# 合展翻转板调度 · preserve_frame_first

按公开约定先保整面框再看装配：第一期限即兑现“先看外面”（嵌片馆接受外面先看），整个原框留在架上的资格贯穿 T1→T2；第二期限改版件到位后合板成整面。

- 总承载: 180000.0 mm³
- T1 兑现看展: ['SET-NORMAL@SIDE-FRONT:full', 'SET-A@SIDE-BACK:outside']
- T2 兑现看展: ['SET-NORMAL@SIDE-FRONT:full', 'SET-A@SIDE-BACK:full']
- 永久净损失容量: 0 mm³；高峰期被推迟(可收回): 90000.0 mm³

## T1

| 侧面 | 挂钩 | 装配组 | 看展形态 | 已兑现 | 架上资格 | 承载(mm³) |
|---|---|---|---|---|---|---|
| SIDE-FRONT | HOOK-FRONT-01 | SET-NORMAL | full | True | full_face_installed | 90000.0 |
| SIDE-BACK | HOOK-BACK-01 | SET-A | outside | True | full_face_held | 90000.0 |

整面已兑现承载: 90000.0 mm³；永久净损失: 0 mm³；本期限未作整面兑现(推迟): 90000.0 mm³；构成: {full=90000.0, outside=90000.0, piece=0, hook_off=0}

## T2

| 侧面 | 挂钩 | 装配组 | 看展形态 | 已兑现 | 架上资格 | 承载(mm³) |
|---|---|---|---|---|---|---|
| SIDE-FRONT | HOOK-FRONT-01 | SET-NORMAL | full | True | full_face_installed | 90000.0 |
| SIDE-BACK | HOOK-BACK-01 | SET-A | full | True | full_face_installed | 90000.0 |

整面已兑现承载: 180000.0 mm³；永久净损失: 0 mm³；本期限未作整面兑现(推迟): 0.0 mm³；构成: {full=180000.0, outside=0, piece=0, hook_off=0}

## 留在架上的资格

- SET-NORMAL: T1=full_face_installed(full) → T2=full_face_installed(full)
- SET-A: T1=full_face_held(outside) → T2=full_face_installed(full)

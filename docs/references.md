# KylinKeystore — Documentation References

This file is a **pointer** to the canonical engineering and production documents.
The real docs live in the centralized `kylin_app` doc repo and are symlinked into
this source repo under `docs/engineering` and `docs/production`.

## ⚠️ Prerequisite — clone the centralized doc repo first

`docs/engineering` and `docs/production` are absolute-path symlinks into
`kylin_app` (Gitee: `KylinLab/kylin_app`) and are not committed to this repo. If
you have not cloned it, both symlinks are broken.

```bash
git clone https://gitee.com/KylinLab/kylin_app $KYLIN_APP_DIR
```

Verify:

```bash
readlink -f docs/engineering   # -> .../kylin_app/draft/KylinKeystore/docs/engineering
readlink -f docs/production    # -> .../kylin_app/draft/KylinKeystore/docs/production
```

## Local

- Engineering docs: `docs/engineering/` →
  `~/dev/KylinLab.OPC/kylin_app/draft/KylinKeystore/docs/engineering/`
- Production docs: `docs/production/` →
  `~/dev/KylinLab.OPC/kylin_app/draft/KylinKeystore/docs/production/`

The canonical engineering documents (`solution.md`, `core_module_design.md`,
`tech_design.md`, `ta_solution.md`, …) are authored in the documentation stage.
Until then the directories exist and are symlinked, but carry no files.

## Remote (fallback)

- Engineering: https://gitee.com/KylinLab/kylin_app/tree/master/draft/KylinKeystore/docs/engineering
- Production: https://gitee.com/KylinLab/kylin_app/tree/master/draft/KylinKeystore/docs/production

## Task → Docs

| Task type | Docs to read |
|-----------|--------------|
| New core capability | `solution.md` → `core_module_design.md` |
| C ABI change | `core_module_design.md` → `solution.md` (cross-language contract) |
| New language wrapper | `solution.md` (wrapper strategy) → `core_module_design.md` |
| Security invariant change | `solution.md` (security posture) → `ta_solution.md` |
| Build / release / distribution | `solution.md` → `plan.md` |

> Do not duplicate document content here. Edit the canonical files under
> `kylin_app/draft/KylinKeystore/`.

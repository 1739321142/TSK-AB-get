# Spine 姿势 + 待机自动合成脚本

脚本：`spine_merge_pose_idle.py`

用途：把一个 Spine 模型中的“姿势/表情动画”（默认 `cut_1`）合成到底层待机动画（默认 `wait_45F`），生成一个新的循环动画，并默认锁定眼睛为睁眼状态、移除眼睛缩放/眨眼轨道。

## 最简单用法

模型是 `.skel` 时：

```powershell
python spine_merge_pose_idle.py model.skel `
  --pose-animation cut_1 `
  --idle-animation wait_45F `
  --open-eye-attachment face_1_eye
```

脚本会输出：

```text
model_merged.json
model_merged.skel
model_merged.atlas
```

`SpineSkeletonDataConverter.exe` 默认应放在 `spine_merge_pose_idle.py` 同级目录，放好后无需填写 `--converter`。脚本也会尝试当前工作目录；脚本不包含任何机器相关的固定路径。

如果转换器在其他位置，可以显式指定：

```powershell
python spine_merge_pose_idle.py model.skel `
  --converter "C:\\path\\to\\SpineSkeletonDataConverter.exe"
```

当前模型的完整示例：

```powershell
python spine_merge_pose_idle.py tf_1097002_m1.skel `
  --pose-animation cut_1 `
  --idle-animation wait_45F `
  --output-animation wait_45F_cut1_auto_no_blink `
  --output tf_1097002_m1_auto.json `
  --skel-output tf_1097002_m1_auto.skel `
  --atlas tf_1097002_m1.atlas `
  --open-eye-attachment face_1_eye `
  --verbose
```

`.json` 输入也支持：

```powershell
python spine_merge_pose_idle.py model.json `
  --pose-animation cut_1 `
  --idle-animation wait_45F `
  --output model_merged.json `
  --no-skel
```

## 合成规则

1. 以待机动画为底层，因此待机动画的循环长度、环境轨道和未被覆盖的细节会保留。
2. 将姿势动画的角色骨骼轨道复制到待机动画，默认排除根/镜头/背景/特效/花瓣等环境骨骼。
3. 将姿势动画中名字包含 `face`、`eye`、`mouth`、`brow`、`cheek` 的槽位表情轨道复制过来。
4. 姿势关键帧只取到待机动画的结束时间；如果最后一帧提前结束，会在循环结束处补一个保持帧。
5. 默认锁眼：眼睛槽位固定为指定附件，并删除眼睛骨骼上的缩放、旋转和位移轨道，因此不会眨眼或挤眼。
6. 原动画不会被删除，新动画名默认为 `<待机>_<姿势>_merged`。

## 常用参数

- `--pose-animation cut_1`：姿势/表情来源动画。
- `--idle-animation wait_45F`：待机底层动画。
- `--output-animation name`：新动画名称。
- `--pose-duration 1.5`：手动指定姿势片段长度；默认使用待机动画长度。
- `--pose-scope body`：默认，只复制非环境骨骼。
- `--pose-scope all`：复制姿势动画中的全部骨骼轨道，适合骨骼命名规范的模型。
- `--pose-bone-regex "^(body|head|arm|leg)"`：按正则精确选择要复制的骨骼；指定后优先于 `--pose-scope`。
- `--open-eye-attachment face_1_eye`：明确指定睁眼附件，推荐在其他模型上使用。
- `--no-eye-lock`：保留原本的眨眼动画，不使用常睁眼逻辑。
- `--face-slot-regex "(?i)(face|eye|mouth|brow|cheek)"`：表情槽位筛选规则。
- `--eye-slot-regex "(?i)(^|_)(eye|eyes)(_|$)"`：眼睛槽位/骨骼筛选规则。
- `--no-skel`：只输出 JSON，不调用 SKEL 转换器。

## 睁眼附件的注意事项

不同模型的命名不统一，例如可能叫 `face_1_eye`、`eye_open`、`eye_normal`。脚本未指定 `--open-eye-attachment` 时，会优先寻找名字包含 `open`、`normal`、`idle`、`default`、`eye_1` 或 `_1_eye` 的附件，否则选择姿势动画遇到的第一个眼睛附件。为避免误选，建议对每个新模型显式指定：

```powershell
--open-eye-attachment eye_open
```

## 文件配套

打开生成的 `.skel` 时，Spine 通常按 `.skel` 文件名查找同名 `.atlas`。脚本会复制 `--atlas` 指定的图集到输出 `.atlas`。图集第一行引用的 PNG 文件名必须在同一目录中存在；脚本不会改写贴图页引用，因此请把原 PNG 一起放在输出目录。

脚本针对 Spine 4.x JSON/SKEL，SKEL 转换依赖 `SpineSkeletonDataConverter.exe`。

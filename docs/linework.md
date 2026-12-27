# Animagine XL 4.0 Opt 清晰线条对照

Animagine XL 4.0 Opt 默认使用 C 方案。未指定尺寸和姿态时，双阶段画布为 1152×1728。可传 width、height，或沿用姿态关键点画布。两轮之间直接传递潜空间。用 refine_user_params 手调第二轮，用 two_pass=false 关闭精修。只有明确要求放大时才传 refine_scale。

## 本机实验 line-52962c5

固定 475126，单张成年女性花园人像，白衬衣、深色大衣、绿色围巾。无 LoRA 或姿态控制。均用 dpmpp_3m_sde_gpu，第一轮 sgm_uniform 36 步 CFG 5.5，第二轮 26 步 CFG 5，同一正负提示词。每次分块解码。原图和 UI 复现文件在本机 ComfyUI output/NodePilot/line-52962c5 下。

|组|路径|观察|
|---|---|---|
|A / B|768×1152 / 1152×1728 单次|分辨率改变也改变了人物占比，不宜直接归因|
|C / D|B 同尺寸 0.32，sgm_uniform / beta|两者眼线和发丝清晰，C 轮廓对比更强|
|E|B 同尺寸 beta 0.65|线条强，人物表情、衣领和发型改变|
|F / G|A 潜空间 nearest-exact 1.5 倍，0.32 / 0.50|G 减少发梢碎线，围巾纹理变化|
|H|A 潜空间 nearest-exact 2 倍，0.32|发丝、眼睛及衣领出现碎线|
|I / J|A 解码后 bicubic 1.5 倍再编码，0.23 / 0.32|两档均偏柔，0.32 未明显恢复发丝细节|

NodePilot 拦截 Animagine XL Opt 的 F、H 组合，即 LatentUpscaleBy 使用 nearest-exact 放大 1.5 或 2 倍后 KSampler 降噪 0.32。手动指定放大时默认降噪 0.50，2 倍下该值未经实测。单种子观察仅作起点。

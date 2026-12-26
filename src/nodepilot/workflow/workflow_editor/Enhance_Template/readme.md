# 工作流增强模板

本目录用于按用户需求整理 ComfyUI 工作流的增强功能。目前仅列出候选方案，尚未实现具体模板。

| 用户需求 | 候选技术 | 所需节点或能力 |
| --- | --- | --- |
| 指定人物姿态 | ControlNet OpenPose | 姿态预处理、ControlNet 加载与应用 |
| 保持人物面部一致 | InstantID、IP-Adapter FaceID | 人脸分析、身份特征注入 |
| 创作特定角色同人图 | Character LoRA | LoRA 加载、角色触发词 |
| 指定画风 | Style LoRA、IP-Adapter | 风格权重加载或参考图特征注入 |
| 保持参考图构图 | ControlNet Depth | 深度估计、深度图控制 |
| 保持线稿结构 | ControlNet Canny、Lineart | 边缘或线稿提取、结构控制 |
| 局部修改 | Inpainting | 蒙版输入、局部重绘 |
| 修复面部细节 | FaceDetailer | 人脸检测、局部细化 |
| 高清放大 | Upscale、Tiled Diffusion | 放大模型加载、分块处理 |
| 多角色区域控制 | Regional Conditioning | 区域划分、分区条件设置与合并 |

选择方案前，先确认基础模型架构、已安装插件提供的节点以及本地可用权重是否相互兼容。

# 本机 LoRA 设置和对照记录

适用底模为 `animagine-xl-4.0-opt.safetensors`。用库存的 `lora_settings` 初选，按需查看兼容性检查的 `metadata` 和 `lora_guide`。规划时同时传入 checkpoint 和 lora，未指定强度时省略两个字段，沿用返回的 arguments。直接搭建时若手调，请同时传 lora_strength 和 lora_clip_strength，单填前者会沿用旧行为同步两路。插入用 strength_model 和 strength_clip。用户指定值优先。

8 个文件均为 SDXL、1024×1024、networks.lora。15000-000003 训练底模为 animagine-xl-4.0-zero.safetensors，dim/alpha 为 128/64，含 UNet、TE1 和 TE2。Wencheng 系列训练底模与实测底模一致，dim/alpha 为 16/8，仅含 UNet，CLIP 设为 0。标签中 wencheng 出现 50/50 次，仅作候选，未单独验证触发效果。最终版与 1500 步版的权重 SHA256 一致，任选其一，避免重复叠加。

|文件|步数 / epoch|MODEL / CLIP|样图|选档理由|
|---|---|---|---|---|
|15000-000003.safetensors|7995 / 3|0.8 / 0.8|01–02|0.8 的发丝轮廓和逆光更强，两档都把深色外套画浅。无确认触发词。|
|wencheng_v1-step00000250.safetensors|250 / 4|0.65 / 0.0|03–04|0.65 保留眼部细节和深色外套，1.0 变成闭眼侧脸。|
|wencheng_v1-step00000500.safetensors|500 / 9|1.0 / 0.0|05–06|1.0 的眼部和围巾轮廓干净，追求发丝与衣物明暗层次可选 0.65。|
|wencheng_v1-step00000750.safetensors|750 / 14|0.65 / 0.0|07–08|0.65 的发丝逆光和围巾褶皱更自然，1.0 轮廓更粗，背景出现横条。|
|wencheng_v1-step00001000.safetensors|1000 / 19|0.65 / 0.0|09–10|0.65 兼顾眼睛细节、衣料阴影和清晰轮廓，1.0 更偏亮色平涂。|
|wencheng_v1-step00001250.safetensors|1250 / 24|0.65 / 0.0|11–12|0.65 的头发高光和围巾阴影有层次，1.0 的眼睛和外套边线更醒目。|
|wencheng_v1-step00001500.safetensors|1500 / 29|0.65 / 0.0|13–14|0.65 保留细发丝和逆光，1.0 更偏粗线平涂。最终版与 1500 步版二选一。|
|wencheng_v1.safetensors|1500 / 30|0.65 / 0.0|13–14|0.65 保留细发丝和逆光，1.0 更偏粗线平涂。最终版与 1500 步版二选一。|

## 测试边界

批次 lora-check-7cb2c53a，00 为无 LoRA 对照。每组从左到右，15000-000003 两路同步测试 0.55、0.8，Wencheng 只改 MODEL 为 0.65、1.0。固定 seed 475126，1024×1024，单张单阶段，dpmpp_3m_sde_gpu / sgm_uniform，36 步，CFG 5.5，denoise 1。所有图均包含 wencheng，场景为阳光花园中的成年女性，深蓝外套、绿色围巾。按轮廓、眼部、光影及服装配色目测选档。未验证角色身份相似度、多种子稳定性或组合强度。

运行时按文件头摘要、大小和底模文件名匹配 [配置](../src/nodepilot/workflow/parameters/lora_profiles.json)，仅注入所选条目。首次建档已核验权重数据摘要，日常调用不重算整个权重。换权重或底模后应重新测试。

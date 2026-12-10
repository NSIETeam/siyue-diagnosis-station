# mimo/ — MiMo 接入模块（只读快照）

`deploy/production/app.py` 直接 `import` 这三个模块供试卷识别与挑题使用，
所以它们必须留在版本库里：新克隆一份仓库，缺这个目录接口会直接 503。

## 三个文件

- `mimo_client.py` — MiMo API 客户端（chat、重试、用量记账）
- `mimo_gateway.py` — 限流与配额闸门（user_rpm / global_rpm / max_inflight / 日调用数 / 日花费）
- `mimo_paper.py` — 试卷识别与结构化抽取

## 同步规则

源在 `mimo-prep/src/`（同工作区的 MiMo 接入准备仓库），这里是它的**只读快照**。

- 不要在 `mimo/` 里直接改逻辑。改了下次同步就被覆盖。
- 需要改就在 `mimo-prep/src/` 改，验证通过后整体覆盖过来，并在提交信息里写明同步到哪个版本。
- 同步前先比对，确认没有本地独有的改动：
  ```
  diff mimo/mimo_client.py  ../../mimo-prep/src/mimo_client.py
  diff mimo/mimo_gateway.py ../../mimo-prep/src/mimo_gateway.py
  diff mimo/mimo_paper.py   ../../mimo-prep/src/mimo_paper.py
  ```

## 密钥

**不在本目录**。密钥、模型配置、用量库都在 `deploy/local/`（0600），已被 `.gitignore` 排除。

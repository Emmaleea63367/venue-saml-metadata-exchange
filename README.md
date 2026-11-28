# 联营 SAML 身份互认
这里保管各业务方交换的本地合成资料。编号、地址和身份均为演练专用。
使用 Python 3.11。如当前环境尚未安装依赖，先运行 `python3 -m pip install -r requirements.txt`。

字段定义和外部资料约定见 [资料说明](docs/materials.md)。

```sh
python3 materials.py
python3 materials.py schools
python3 -m compileall -q materials.py federation tests federation_report.py
python3 -m unittest discover -s tests
```

资料工具可列出资料集合或读取某一集合。测试核对资料格式、业务引用以及适用的协议样本。

## 联营核验演练（federation）

`federation/` 用本地元数据、学校登录往返和两个场馆的预约入口落地身份互认规则，
`federation_report.py` 是值班端入口：

```sh
python3 federation_report.py            # 全部视图
python3 federation_report.py venues     # 各馆下载/启用了哪个序号、实际选中哪些证书
python3 federation_report.py logins     # 五个 SAML Response 的逐项核验结论
python3 federation_report.py channels   # 每个学校在哪家馆还有可用身份通道
python3 federation_report.py view       # 本人可见的入口与须重新核验的原因
python3 federation_report.py --json     # 机读摘要
```

规则与视图的对应关系见 [演练说明](docs/federation.md)。

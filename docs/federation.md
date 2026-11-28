# 联营核验演练说明

本演练只使用仓库约定的受支持 SAML 子集（单断言、签名覆盖整个 Response、
RSA-SHA256、排他规范化）和 `wire/` 下的合成密钥，不连接第三方 IdP。

## 模块划分

| 模块 | 职责 |
| --- | --- |
| `federation/wire.py` | 资料读取、UTC 与营业分钟换算、证书指纹与简称 |
| `federation/metadata.py` | 元数据封套、发行签章、登记范围、full/patch 与序号 |
| `federation/venues.py` | 场馆独立的接收/启用状态机、紧急停用、兼容许可、按时刻回放 |
| `federation/login.py` | SAML Response 六项实际核验 |
| `federation/drafts.py` | 草稿保留、本人重新核验、场馆授权独立性 |
| `federation/engine.py` | 装配资料并执行五个登录样本 |
| `federation/console.py` | 值班端与场馆登录视图 |

## 信任规则如何落地

1. **两类身份材料分开。** 发行渠道签章只在 `publishers.json` 登记的凭据下核验；
   元数据内的 KeyInfo 不能给自己增加信任权。`metadata-20.xml` 由未登记的
   `registry-a-next` 签章，即使签名本身自洽，整包也不建立信任。
2. **登记范围限定可发布的 entityID。** `metadata-19.xml` 是 registry-a 的 patch，
   其中夹带的 `other-school` 超出登记范围，只证明包的来处，不替该学校建立信任。
3. **全量替代与补遗不同。** full 包按发布者全量替换快照（已登记学校消失即移除），
   patch 只增改、不删除。
4. **下载不等于可用。** `deployments.json` 的 `received` 只入收件箱；`active` 才改变
   生效配置。东馆在 612 启用序号 18，西馆仅在 610 下载、未启用，因此仍停在 17。
5. **紧急停用立即生效且不可被旧资料带回。** N-2 在营业分钟 620 对 SC-E 的
   `school-old` 停用；西馆 622 再次 active 序号 17 时，旧键被剥离并在收件箱留拦截记录。
6. **兼容期需要明确许可。** N-1 的 `plan_overlap` 允许 `school-old` 使用到 640；
   东馆 609 收到的旧键声明在停用前、且处于许可窗口内，接受；窗口含起点、不含到期点。
7. **停用可限定学校或整张键。** `notices.json` 中 `school` 为空字符串即整键停用；
   本演练 N-2 只限定 SC-E，因此 SC-W 用同一物理键的独立会话不受影响。

## 登录核验（逐项实际执行）

`federation/login.py` 对每个 Response 核验：签名（用声明时刻场馆生效配置中的键实际验签）、
学校登记与场馆信任名单、Destination/Recipient/Audience 三处接收方、
InResponseTo 与 SubjectConfirmationData 的请求关联、断言有效时间，以及 scope 主体范围。
声明按其 IssueInstant 时刻已生效的配置判定，事后的停用不追溯否定停用前的正常登录。

五个样本的结论：

| 样本 | 结论 | 原因 |
| --- | --- | --- |
| response-east-old | 接受 | 609 时东馆生效序号 17，旧键在兼容许可内、停用尚未生效 |
| response-east-new | 接受 | 序号 18 已启用，新签名键 school-new 核验通过 |
| response-west-old | 拒绝 | 621 时旧键已对 SC-E 停用，622 的重新激活不能把键带回 |
| response-west-other | 接受 | 停用只限定 SC-E，SC-W 的独立会话与草稿照常 |
| response-east-student | 拒绝 | scope=student，场馆与学校登记均只接受 teacher |

## 草稿与场馆独立性

- B-3（东馆/SC-E）：本人经 school-new 重新核验，可提交。
- B-4（西馆/SC-E）：旧引用命中停用，草稿保留给本人，须用仍受认可的身份重新核验；
  东馆放行同一学校不构成西馆授权。
- B-5（西馆/SC-W）：另一条可独立证明、未受影响的会话，照常办理。

值班端的通道视图按营业分钟 640 的状态给出：SC-E 在东馆可用、在西馆中断
（西馆需启用已下载的序号 18），SC-W 在两馆均可用。

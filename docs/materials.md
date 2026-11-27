## 联营 SAML 身份互认的资料
JSON 文件为 UTF-8。每张表有 `id`，该编号在所属集合中唯一。空字符串表示没有值或不适用。零是明确观测值。除另有说明，数字时间以资料所用当地营业日的零点起算，单位为分钟。带发生与接收时间的记录保留两者，单独给出一项的记录无需再推定另一项。时间窗口含起点、不含到期点，日期另有日期规则。

### `schools.json`
学校 entityID 是命名完整的来源，subject 值归学校管理。
字段为 `id`、`entity`、`channel`、`allowed_scope`。

### `venues.json`
本地协议演练的依赖方信息。域名仅作协议内标识。
字段为 `id`、`entity`、`callback`、`schools`、`scope`。

### `deployments.json`
场馆独立报告收到或启用的发行序号。
字段为 `id`、`venue`、`channel`、`serial`、`at`、`action`。
所用外部记录引用为 `venue` 对应 `venues.id`。

### `notices.json`
联合运营方可信通知。plan_overlap 的 from_time 为旧键截止，stop 为立即生效的边界。
字段为 `id`、`school`、`key`、`from_time`、`received_at`、`kind`。
所用外部记录引用为 `school` 对应 `schools.id`。

### `drafts.json`
预约草稿的稳定拥有者和入口，creator_reference 只记录之前接入的本地认证引用。
字段为 `id`、`venue`、`school`、`subject`、`creator_reference`。
所用外部记录引用为 `venue` 对应 `venues.id`、`school` 对应 `schools.id`。

### 本地 SAML 交换
`wire/` 中的 XML 是本地 HTTP 表单交换时的原始资料。浏览器与服务器可使用本地 URL，XML 内的域名只作约定标识。支持有明确 ID 的完整且签名的元数据根节点，以及单断言、签名覆盖整个响应的 SAML Response，示例用 RSA-SHA256 和排他规范化。项目不需要接第三方 IdP，也不处理加密断言。响应以表单 SAMLResponse 字段携带 Base64 XML。requests.json 是场馆已有的请求记录。
每个注册渠道的已知签章凭据和可发布的 entityID 列在 publishers.json。原始签名证明可用 `.crt` 公钥核验。证书简称与其 SHA-256 指纹对应表在 certificate_labels.json。metadata 文件的序号和 full/patch 含义是发行方扩展，与 SAML 证书自身序号无关。场馆演练时钟与 XML UTC 时间相差八小时。

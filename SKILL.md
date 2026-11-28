---
name: felix-toastmasters-agenda
description: 将 Toastmasters 角色接龙、会议说明或旧会单参考，转成时间重新闭合的一页 A4 中文、英文或双语会单。用于例会议程、角色接龙转会单、时间重算、自然语言修改以及 PDF/PNG 交付。
---

# Felix Toastmasters Agenda

Super AI Lab头马俱乐部是原明源云 AI Lab 的现名。日常新任务即使使用旧称，也把 `club.name` 与 `--club-profile` 都设为 `Super AI Lab头马俱乐部`；简称 Super AI Lab 同样归一到这个完整名称。明确复现历史会单时，保留当时名称并使用原 profile，不覆盖历史资料。新 profile 已存在于本机及包内，旧 profile 留作历史使用。

新 profile 暂不设默认地点，也不继承有争议的“明源云员工入会例外”。本期地点必需时按本期材料确认；需要展示入会条件时先确认规则。已保存的会费、官员与其他资料不因名称变化改写。只有本次明确确认的地点和条件才进入成品，临时信息不自动保存为长期规则。

核心价值：继承俱乐部稳定内容，识别本期变化，自动完成加减计算，让整场会议重新闭合。

用户只需提供角色接龙、本期说明和自然语言修改。Agent 负责确认信息和调用程序；时间计算、排版与文件检查交给程序。

## 1. 内容确认

### 1.1 识别并逐步补充

先说明已识别的俱乐部、日期时间、角色、演讲、特殊环节和当前进度。只问会影响负责人、流程、文字内容或时间闭合，且当前无法判断的问题。用户可以通过多轮对话逐步补充；每轮都承接已经确认的内容，不重复追问。相关且容易回答的问题可以一起问，但不要为了“一次完成”把沟通变成表单。

- 特殊环节必须有标题、负责人、时长和相对位置。
- 保留即兴演讲时，每期必须确认即兴时长；有即兴点评时也必须确认点评时长，可以先建议为即兴时长的一半。
- 未给合影休息或真情分享时长时，明确问：`我为你默认安排了合影＋休息10分钟，真情分享10分钟，你觉得 OK 吗？` 用户确认后才写入本期安排；不得用剩余时间静默改变。
- 没有“真情分享”角色时只确认一次：`有：负责人姓名；没有：取消。`
- 如果接龙里漏了多个标准环节（例如会长、事务官、嘉宾介绍、颁奖、拍照官），不要一连串报错追问，一次性打包问清“是总主持兼任，还是本期取消”，并在 `agenda_overrides` 里落实。
- 程序算出超时或有剩余空档时，直接帮用户算好 **2 个一键闭合选项**（如调整即兴/分享时长，或按预计结束时间延长/提前结束），让用户直接选，不要把加减法留给用户自己算。
- 事务官开场、会议规则和规则介绍视为同一环节。点评必须位于对应演讲之后；总点评与真情分享都在收尾区，两者先后按用户需要。

角色接龙里的活动介绍、宣传亮点、邀请文案和群公告话术默认只用于理解主题，不进入会单。主题、今日一词等明确字段正常保留；只有用户明确要求时才展示宣传全文。

俱乐部介绍、官员名单、真实入会方式、二维码和 Pathways 属于可选内容。没有真实资料就不展示，也不生成占位话术。用户说“没有其他内容”或“纯会单”时，不继承任何可选信息。

俱乐部简介、常用地点、会单语言、官员名单、真实入会方式和入会二维码可以保存为 profile。用户首次提供或更新这些内容时，合并询问：

> 这些属于俱乐部长期资料。是否为你保存？保存后，下次做会单不用再重复提供，只需告诉我本期角色接龙和变化。

用户选择保存时才创建或更新 profile；主题、演讲、当期角色、临时地点和特殊环节永远不写入 profile。本期明确事实始终优先于 profile。

Skill 可以内置经过授权公开的俱乐部 profile。命中内置 profile 时直接沿用并告诉用户下次只需提供本期角色与变化；用户后续确认的本地 profile 优先于内置版本。

每轮问题都尽量具体，并给简单的回答示例。信息接近齐全时询问：

> 是否还有其他希望呈现在会单上的？

### 1.2 生成完整文字确认稿

必要信息齐全后，把本期事实写入内部 `simple_version: 1` JSON（用户不接触 JSON）。直接按下面模板填写，只写已确认事实，不要新增未列出的字段名：

```json
{
  "simple_version": 1,
  "club": {
    "name": "俱乐部完整名称",
    "language": "zh"
  },
  "meeting": {
    "number": "245",
    "date": "2026-09-09",
    "start": "19:30",
    "end": "21:30",
    "location": "会议地点",
    "theme": "本期主题",
    "word_of_day": "今日一词",
    "manager": "会议经理姓名",
    "president": "会长姓名"
  },
  "roles": [
    {"role": "事务官", "person": "姓名"},
    {"role": "总主持", "person": "姓名"},
    {"role": "时间官", "person": "姓名"},
    {"role": "哼哈官", "person": "姓名"},
    {"role": "语法官", "person": "姓名"},
    {"role": "嘉宾介绍", "person": "姓名"},
    {"role": "真情分享", "person": "姓名"},
    {"role": "总点评", "person": "姓名"},
    {"role": "颁奖主持", "person": "姓名"}
  ],
  "speeches": [
    {"speaker": "演讲者", "title": "题目", "project": "Pathways项目", "minutes": 7, "evaluator": "点评者", "evaluation_minutes": 3}
  ],
  "impromptu": {"host": "即兴主持", "minutes": 15, "evaluator": "即兴点评", "evaluation_minutes": 7},
  "backstage": [
    {"role": "拍照官", "person": "姓名"},
    {"role": "场控/PPT", "person": "姓名"},
    {"role": "投票链接", "person": "姓名"}
  ],
  "special": [
    {"title": "工作坊标题", "owner": "负责人姓名", "minutes": 20, "after": "嘉宾介绍"}
  ],
  "agenda_overrides": [
    {"id": "photo_break", "minutes": 10},
    {"id": "sharing", "minutes": 10}
  ]
}
```

常见写法速查（避免字段报错）：

- `roles` 每项键名是 `role` 和 `person`（不是 `id`）；**即兴主持写 `impromptu.host`，拍照/场控/投票写 `backstage`，不要放进 `roles`**。没有某角色就省略该项；没有即兴时 `"impromptu": null`；没有特殊环节时 `"special": []`。
- 没有真情分享时，在 `agenda_overrides` 里写 `{"id": "sharing", "enabled": false}`。
- 没有拍照官但保留合影休息时，在 `agenda_overrides` 里补负责人：`{"id": "photo_break", "minutes": 10, "owner": "负责人姓名"}`。
- 用户明确说“没有其他内容”“纯会单”时，在 `meeting` 里写 `"support_components": [], "custom_support_blocks": []`。
- 超时经用户明确同意 N 分钟后，不改 `meeting.end`，也不把超时写进 JSON，改为在命令里加 `--confirm-overtime-minutes N`。
- 英文会单 `club.language` 写 `"en"`，中英双语写 `"bilingual"`。

运行下面命令（把 `<本Skill目录>` 替换为本 Skill 实际所在目录路径；Windows 若没有 `python3`，直接改用 `python`）：

```bash
python3 "<本Skill目录>/scripts/run_agenda.py" confirm meeting.json \
  --club-profile "俱乐部完整名称" --output-dir output
```

用户明确要求保存长期资料时增加 `--update-club-profile`，新建和更新都需要此标记。不带标记时只复用已有本地或内置 profile；没有可复用资料也照常生成本期会单，不自动保存长期资料。程序自行查找 profile；Agent 直接按上面模板和报错提示修正 JSON，不预读 profile、源码、目录或命令帮助。

程序检查后，按实际结果继续和用户沟通：

- 信息仍不足（`needs_input`）：说明还缺什么，继续对话，不生成图片。
- 计算发现超时：告诉用户准确超时多久、预计几点结束，请用户选择延长或调整内容；未同意前不继续。
- 文字稿已经准备好（`text_confirmation_ready`）：完整展示 `agenda.md`，请用户确认，不能只给摘要。
- 俱乐部长期资料刚刚保存成功（`profile.status` 为 `created` 或 `updated`）：告诉用户真正记住了哪些资料，以及下次可以少提供什么。`reused` 只表示本期沿用了旧资料，不能说成刚刚保存。
- 命中 Skill 内置公开资料（`profile.status` 为 `bundled`）：说明已自动使用哪些俱乐部资料；不能声称写入了用户本机。

文字确认稿必须包含最终会单会出现的基本信息、完整流程、负责人、时长、演讲题目、Pathways、俱乐部介绍、官员名单、入会信息和时间闭合结果。用户确认前不生图。

## 2. 文字确认后生图

用户明确回复“确认出图”“内容确认”或同义表达后，只使用文字确认稿对应的 `agenda.computed.json` 和 `facts_sha256`：

```bash
python3 "<本Skill目录>/scripts/run_agenda.py" image output/agenda.computed.json \
  --confirmed-sha256 "程序返回的 facts_sha256" --output-dir output
```

`image` 不再解析角色接龙、不读取 profile、不重新计算内容。文字发生任何变化，旧编号立即失效，必须回到内容确认。

返回 `preview_ready` 后按 `delivery_mode` 回复用户：

- `delivery_mode` 为 `full`（正常）：直接展示 `agenda.preview.png`，同时保留对应 `PDF` 和可编辑带公式的 `Excel`（若 `outputs.xlsx` 存在），并告知完整文件路径。
- `delivery_mode` 为 `fallback_no_browser`（本机无 Chrome/Edge）：不要当成失败，直接交付离线可打印的 `agenda.preview.html`（提示用户双击用任意浏览器打开、点右上角按钮即可存一页 A4 PDF）和可编辑 `Excel`（`agenda.preview.xlsx`，改任意时长会自动重算整张表时间）。

## 3. 修改与交付

- 姓名、顺序、时长或正文变化：更新本期输入，回到 `confirm`，展示新的完整文字稿。
- 纯视觉变化：只支持 `view.patch.json` 内的微调——字号（`{"design": {"text_scale": "large"}}`）、紧凑度（`{"density": "compact"}`）、对比度（`{"design": {"contrast": "soft"}}`）及列/卡片顺序，带 `--view-patch view.patch.json` 重跑 `image`。不支持改整体配色、换官方 Logo 或手改 HTML/CSS，遇到超出范围的要求直接说明并建议用附带的 Excel 版或保持原样。
- 用户说“直接导出”“可以”“OK”或“就这样”：只运行 `final`，原样交付用户已经看到的最终文件（PDF/PNG/Excel，或无浏览器时的 HTML/Excel），不重新排版。

```bash
python3 "<本Skill目录>/scripts/run_agenda.py" final \
  output/agenda.preview.html --output-dir output
```

## 不变要求

- 程序只根据已确认时长计算开始时间、结束时间、转场和差额，不反推即兴、合影休息或真情分享时长。
- 成品为一页 A4，使用官方 Logo，清晰可读，不裁切、不隐藏；有浏览器出 PDF/PNG，无浏览器自动兜底离线 HTML，并尽量附带含自动时间重算公式的 Excel 可编辑版。
- 支持中文、英文和中英双语。
- 最终回复只说明会单已完成、时间是否闭合、修改是否落实，并给出可点开的完整交付文件路径。

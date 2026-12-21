// Chinese UI text serves as the lookup key for its English translation.
export const english: Record<string, string> = {
  源代码: "Source code",
  "处理暂时中断，请检查连接或设置后恢复当前步骤":
    "Processing interrupted. Check your connection or settings, then resume.",
  结束时间不能早于开始时间: "End date cannot precede start date.",
  请提供一个非空文件或一份文本: "Provide a non-empty file or text.",
  读取履历文件: "Reading resume file",
  "MODEL_AUTH_FAILED：OpenAI API Key 无效或已撤销，请检查系统设置。":
    "MODEL_AUTH_FAILED: OpenAI API key invalid or revoked. Check Settings.",
  "MODEL_PERMISSION_DENIED：当前 API Key 无权使用所配置的模型。":
    "MODEL_PERMISSION_DENIED: The API key cannot access the configured model.",
  "MODEL_NOT_FOUND：所配置的模型不存在或当前账号不可用。":
    "MODEL_NOT_FOUND: The configured model does not exist or is unavailable to this account.",
  "MODEL_QUOTA_EXCEEDED：OpenAI API 余额或额度不足，请检查计费设置。":
    "MODEL_QUOTA_EXCEEDED: OpenAI API balance or quota is insufficient. Check billing.",
  "MODEL_RATE_LIMITED：OpenAI 请求频率超限，自动重试后仍未恢复。":
    "MODEL_RATE_LIMITED: OpenAI rate limit exceeded; retry did not recover.",
  "MODEL_REQUEST_INVALID：模型不支持此结构化请求，或输入超出模型限制，请检查模型配置。":
    "MODEL_REQUEST_INVALID: The model does not support the request or input exceeds its limits. Check configuration.",
  "MODEL_NETWORK_ERROR：无法连接 OpenAI 或响应超时，自动重试后仍未恢复。":
    "MODEL_NETWORK_ERROR: OpenAI connection failed or timed out even after retry.",
  "MODEL_SCHEMA_INVALID：模型返回的数据未通过结构校验，重新请求后仍未通过。":
    "MODEL_SCHEMA_INVALID: Model output failed schema validation even after retry.",
  "MODEL_REFUSED：模型拒绝本次请求，未生成可用结果。":
    "MODEL_REFUSED: The model refused the request and produced no usable result.",
  "MODEL_INCOMPLETE：模型响应未完整结束，重新请求后仍未完成。":
    "MODEL_INCOMPLETE: The model response remained incomplete after retry.",
  "MODEL_FAILED：模型处理未完成，请稍后重试。":
    "MODEL_FAILED: Model processing failed. Try again later.",
  "LLM_NOT_CONFIGURED：请在系统设置配置 API Key 和模型名称":
    "LLM_NOT_CONFIGURED: Configure your API key and model name in Settings.",
  "PDF_PASSWORD_REQUIRED：请先移除 PDF 密码后再上传。":
    "PDF_PASSWORD_REQUIRED: Remove the PDF password before uploading.",
  "IMPORT_TOO_LARGE：履历最多支持 30 页，请上传精简版本。":
    "IMPORT_TOO_LARGE: Resumes may contain at most 30 pages. Upload a shorter version.",
  "NO_TEXT：文件没有可提取文本，请粘贴履历。":
    "NO_TEXT: The file contains no extractable text. Paste your resume.",
  "IMPORT_TOO_LARGE：提取文本超过 120000 字符，请精简。":
    "IMPORT_TOO_LARGE: Extracted text exceeds 120,000 characters. Shorten it.",
  "OCR_UNAVAILABLE：扫描件需要本地 macOS OCR；请上传含文字的 PDF 或粘贴履历。":
    "OCR_UNAVAILABLE: Scans require local macOS OCR. Upload a text-based PDF or paste your resume.",
  "OCR_FAILED：本地扫描件识别未完成，请重试或粘贴履历文字。":
    "OCR_FAILED: Local scan recognition failed. Retry or paste your resume text.",
  语言: "Language",
  实习申请工作台: "Internship Application Workspace",
  "管理员已建立，请登录": "An administrator already exists. Please sign in.",
  "登录尝试过多，请在 15 分钟后重试":
    "Too many login attempts. Try again in 15 minutes.",
  "用户名或密码不正确，或账号已停用":
    "Incorrect username or password, or the account is disabled.",
  当前密码不正确: "Incorrect current password.",
  只有管理员可以管理用户: "Only administrators can manage users.",
  "角色只能为 admin 或 user": "Role must be admin or user.",
  用户名已存在: "Username already exists.",
  无效角色: "Invalid role.",
  用户不存在: "User not found.",
  必须保留至少一名启用的管理员:
    "At least one enabled administrator must remain.",
  不允许跨域写入: "Cross-origin writes are not allowed.",
  "会话验证失败，请刷新后重试":
    "Session verification failed. Refresh and try again.",
  请求字段校验失败: "Request field validation failed.",
  模型连接与结构化输出校验通过:
    "Model connection and structured output validation passed.",
  "联网批次工具执行、结果分块与引用解析通过；与大模型共用 API Key 和模型":
    "Web search execution, result grouping and citation parsing passed; the API key and model are shared.",
  同一操作标识不能用于不同内容:
    "The same operation identifier cannot be used for different content.",
  "需要有效的 Idempotency-Key": "A valid Idempotency-Key is required.",
  "已有资料导入正在处理，请等待完成":
    "A profile import is already in progress. Wait for it to finish.",
  记录不存在: "Record not found.",
  "此工作已停止，请返回当前工作":
    "This work has stopped. Return to current work.",
  "新工作会停止未完成的简历。已有 PDF 保留，请确认后继续":
    "New work will stop unfinished resumes. Existing PDFs are preserved. Confirm to continue.",
  等待处理: "Waiting to process",
  等待执行: "Waiting to run",
  "求职意愿版本已变化，请保存后重新开始":
    "Job preferences have changed. Save and restart.",
  选择中包含不属于当前工作的岗位:
    "The selection contains jobs outside the current work.",
  "选择已经提交，不能再覆盖":
    "The selection is already confirmed and cannot be overwritten.",
  "选择已有变化，请刷新后重试":
    "The selection has changed. Refresh and try again.",
  请等待搜索结束并至少选择一个岗位:
    "Wait for the search to finish and select at least one job.",
  "文件暂不可用，请恢复当前步骤":
    "The file is unavailable. Resume the current step.",
  "文件校验失败，请恢复当前步骤":
    "File validation failed. Resume the current step.",
  "题目或回答版本已变化，请刷新后继续":
    "Questions or answers have changed. Refresh to continue.",
  回答不属于当前题目集:
    "An answer does not belong to the current question set.",
  "请回答每个问题；没有可补充内容可填写“无”":
    "Answer every question. Enter “None” if you have nothing to add.",
  "单个回答超过 16000 字符，请精简":
    "An answer exceeds 16,000 characters. Shorten it.",
  "处理已暂停。请检查系统设置或连接后恢复当前步骤，已完成内容会保留。":
    "Processing is paused. Check settings or your connection, then resume. Completed content is preserved.",
  此任务无法继续: "This task cannot be resumed.",
  "上次请求已发出但没有可复用结果，恢复可能重新计费，请明确确认":
    "The previous request has no reusable result. Resuming may incur another charge; confirm to continue.",
  "上次请求结果未知，请显式恢复当前步骤":
    "The last request result is unknown. Explicitly resume this step.",
  此任务已停止: "This task has stopped.",
  完成: "Complete",
  "文件没有可识别文字，请更换文件或粘贴履历":
    "No readable text found. Choose another file or paste your resume.",
  搜索已停止: "Search stopped.",
  "检索没有继续取得进展，已暂停以避免重复调用。可修改条件，或恢复搜索以尝试新范围。":
    "Search made no further progress and was paused to avoid repeated calls. Change criteria or resume with a new scope.",
  "现有资料不足以生成正文，请补充经历后开启新工作":
    "Not enough profile information to write a resume. Add experience and start new work.",
  请先完成前一个岗位: "Complete the previous job first.",
  "问题内容为空，请恢复当前步骤":
    "Questions are empty. Resume the current step.",
  "没有已保存的简历正文，请恢复写作步骤":
    "No saved resume content. Resume writing.",
  简历正文校验失败: "Resume content validation failed.",
  资料版本不存在: "Profile version not found.",
  "资料已有新版本，当前编辑已保留；请重新打开资料后合并保存":
    "A newer profile version exists. Your edits are preserved; reopen the profile and merge before saving.",
  "存在重复条目，请重新添加": "Duplicate entries found. Add them again.",
  "求职意愿已有新版本，请重新加载后保存":
    "A newer version of job preferences exists. Reload before saving.",
  文本与文件应提供其中一项: "Provide either text or a file.",
  "文件超过 10MiB": "File exceeds 10 MiB.",
  "PDF 格式不匹配": "Invalid PDF format.",
  "DOCX MIME 类型不匹配": "Invalid DOCX MIME type.",
  "DOCX 格式无效或解压体积过大":
    "Invalid DOCX format or expanded file too large.",
  不支持含宏的文档: "Documents containing macros are not supported.",
  "DOCX 文件损坏或并非有效的 Office 文档":
    "The DOCX is damaged or is not a valid Office document.",
  "仅支持 PDF/DOCX": "Only PDF/DOCX files are supported.",
  识别履历中的资料与经历: "Extracting profile details and experience",
  分析岗位正文: "Analyzing job description",
  评估岗位匹配: "Evaluating job fit",
  编写简历内容: "Writing resume content",
  检查简历内容: "Checking resume content",
  提取申请问题: "Extracting application questions",
  准备申请答案: "Preparing application answers",
  解析求职意愿: "Parsing job preferences",
  "模型处理中，请稍候": "Model processing, please wait",
  "识别扫描件文字（本地 OCR）": "Recognizing scanned text (local OCR)",
  "请在系统设置配置 API Key 和模型名称":
    "Configure the API key and model name in Settings.",
  "模型未返回完整结果，请恢复当前步骤":
    "The model returned an incomplete result. Resume the current step.",
  "模型请求未完成，请检查连接、模型权限与 API 额度后恢复当前步骤":
    "Model request incomplete. Check the connection, model access and API quota, then resume.",
  "联网响应未完整结束，请恢复搜索":
    "Web search response incomplete. Resume search.",
  "模型未执行搜索，请调整条件或恢复搜索":
    "The model did not search. Adjust criteria or resume.",
  "没有实际联网动作，请检查模型是否支持联网后恢复搜索":
    "No web search occurred. Check whether the model supports web search, then resume.",
  "搜索结果格式未通过校验，请恢复搜索":
    "Search result format failed validation. Resume search.",
  "搜索批次信息损坏，请恢复搜索":
    "Search batch data is damaged. Resume search.",
  "本批岗位没有通过完整性或引用校验，请恢复搜索":
    "This batch failed completeness or citation validation. Resume search.",
  "请在系统设置配置共用 API Key 和模型名称后恢复搜索":
    "Configure the shared API key and model name in Settings, then resume search.",
  "联网搜索暂时中断，请检查连接、模型权限与 API 额度后恢复搜索":
    "Web search interrupted. Check connection, model access and API quota, then resume.",
  岗位详情: "Job details",
  简历: "Resume",
  "PDF 文字或版面检查未通过，请恢复生成步骤":
    "PDF text or layout validation failed. Resume generation.",
  "PDF 缺少正文文字，请恢复生成步骤":
    "PDF is missing body text. Resume generation.",
  请求失败: "Request failed",
  准备范围与本人事项: "Preparation scope and personal actions",
  恢复准备: "Resume preparation",
  暂不申请: "Skip application",
  "这是新的准备草稿，原提交历史保留。":
    "This is a new draft. Previous submission history is preserved.",
  "当前版本已记录提交。继续修改将创建新准备草稿，原快照保持不变。":
    "This version has a recorded submission. Further edits will create a new draft without changing the original snapshot.",
  "我已补充当前可见的全部问题（不代表网站完整表单）":
    "I have answered all currently visible questions (not necessarily the entire website form)",
  "已知悉需本人在招聘网站处理：":
    "I understand I must handle this on the employer's website: ",
  "勾选仅表示已知悉处理事项，不代为同意声明，也不确认外部提交。":
    "Checking this only acknowledges the action; it does not accept any terms or confirm external submission.",
  "草稿冲突：候选输出待采用":
    "Draft conflict: candidate output awaiting approval",
  "后台结果未覆盖你的编辑。选择逐题采用后才写入当前草稿。":
    "Background results have not overwritten your edits. Accept individual answers to apply them to your draft.",
  已采用此题候选结果: "Candidate answer accepted",
  采用此题: "Accept answer",
  此题已加入重新生成任务: "Question queued for regeneration",
  重新生成此题: "Regenerate answer",
  已从本地草稿移除题目: "Question removed from local draft",
  移除误提取题目: "Remove incorrectly extracted question",
  "限制：": "Limit: ",
  词: "words",
  字符: "characters",
  "；字数按空白分隔统计。": "; words are counted using whitespace.",
  岗位方向: "Role / Function",
  "行业 / 主题": "Industry / Topic",
  地区: "Location",
  工作方式: "Work mode",
  实习周数: "Internship duration (weeks)",
  毕业日期: "Graduation date",
  工作资格: "Work authorization",
  担保要求: "Sponsorship",
  薪酬: "Pay",
  排除公司: "Excluded companies",
  发布日期: "Posting date",
  最早入职: "Earliest start",
  最晚结束: "Latest end",
  要求找到的项目数量请填写正整数:
    "Enter a positive integer for the target number of jobs.",
  "开始新搜索会停止当前未完成的简历。已有 PDF 会保留。继续？":
    "Starting a new search will stop unfinished resumes. Existing PDFs will be kept. Continue?",
  求职意愿已保存: "Job preferences saved",
  "正在读取求职意愿…": "Loading job preferences…",
  "你想找到什么样的机会？": "What kind of opportunity are you looking for?",
  "按你的条件搜索，每个勾选岗位生成一份简历。":
    "Search using your criteria and generate one resume for each selected job.",
  "求职分类（选填）": "Employment type (optional)",
  不限分类: "All types",
  实习: "Internship",
  兼职: "Part-time",
  全职工作: "Full-time",
  合同工作: "Contract",
  要求找到的项目数量: "Target number of jobs",
  "条件 ": "Criterion ",
  " 维度": " field",
  " 要求": " requirement",
  硬性要求: "Hard requirement",
  仅为偏好: "Preference only",
  " 描述": " description",
  用你自己的话描述条件: "Describe the criterion in your own words",
  "删除条件 ": "Remove criterion ",
  添加条件: "Add criterion",
  补充说明: "Additional notes",
  "还有哪些希望搜索时考虑的事情？": "What else should the search consider?",
  必须满足的条件请添加为硬性要求:
    "Add must-have criteria as hard requirements.",
  保存意愿: "Save preferences",
  "正在保存…": "Saving…",
  开始搜索: "Start search",
  教育经历: "Education",
  技能: "Skill",
  经历: "Experience",
  添加: "Add ",
  "写下你会使用的工具与方法。": "List the tools and methods you know.",
  添加一段: "Add an entry under ",
  "，或从履历导入。": ", or import it from your resume.",
  删除: "Remove ",
  技能名称: "Skill name",
  名称: "Name",
  "学校 · 学位 / 专业": "School · Degree / Major",
  "例如 Python": "e.g. Python",
  "单位 / 项目 · 职务": "Organization / Project · Role",
  经历时间: "Dates",
  " 开始时间": " start date",
  至: "to",
  " 结束时间": " end date",
  至今: "Present",
  "只知道月份可填 MM/YYYY，只知道年份可填 YYYY。":
    "Use MM/YYYY if only the month is known, or YYYY if only the year is known.",
  技能描述: "Skill description",
  经历描述: "Experience description",
  标题: "Title",
  学校: "School",
  学位: "Degree",
  专业: "Major",
  机构: "Organization",
  开始时间: "Start date",
  结束时间: "End date",
  完成的工作: "Work completed",
  工具: "Tool",
  结果: "Outcome",
  量化结果: "Quantified result",
  职责: "Responsibility",
  美国工作许可: "US work authorization",
  目前需要担保: "Sponsorship required now",
  未来需要担保: "Sponsorship required in the future",
  最早开始日期: "Earliest start date",
  可用周数: "Available weeks",
  事实字段: "Fact field",
  已确认: "Confirmed",
  待确认: "Pending confirmation",
  移除此事实: "Remove fact",
  资格事实值: "Eligibility fact value",
  未知: "Unknown",
  是: "Yes",
  否: "No",
  "原文：": "Original: ",
  确认此事实: "Confirm fact",
  添加申请事实: "Add application fact",
  添加事实: "Add fact",
  "处理已暂停，已有内容会保留。请检查连接和系统设置后恢复。":
    "Processing is paused. Existing content is preserved. Check your connection and settings before resuming.",
  "上次模型请求已发出但结果未知，重新请求可能计费。继续恢复当前步骤？":
    "The previous model request was sent but its result is unknown. Retrying may incur charges. Resume this step?",
  "正在恢复…": "Resuming…",
  恢复当前步骤: "Resume current step",
  必须为正整数: " must be a positive integer",
  搜索条目上限: "Search item limit",
  目标合格数: "Target qualified jobs",
  最多搜索轮数: "Maximum search rounds",
  "搜索条目上限不能超过 200": "Search item limit cannot exceed 200",
  "最多支持 10 轮搜索": "A maximum of 10 search rounds is supported",
  目标合格数不能超过搜索条目上限:
    "Target qualified jobs cannot exceed the search item limit",
  请填写条件值或删除空条件:
    "Enter a criterion value or remove the empty criterion",
  "实习周数必须为正数，请勿混入字母":
    "Internship duration must be a positive number without letters",
  "薪酬请填写金额对象，工作资格或担保请填写 true / false":
    "For pay, enter an amount object; for authorization or sponsorship, enter true / false",
  最晚结束日期不能早于最早可入职日期:
    "Latest end date cannot precede earliest start date",
  已处理: "Processed",
  "/ 最多": "/ up to",
  条: "items",
  "P1 优先申请": "P1 Apply first",
  "P2 值得考虑": "P2 Consider",
  "P3 可作备选": "P3 Backup option",
  合格: "Qualified",
  处理未完成: "Processing incomplete",
  已排除: "Excluded",
  "已提交（用户标记）": "Submitted (user marked)",
  待补充: "Needs input",
  材料已备好: "Materials ready",
  准备中: "Preparing",
  检查通过: "Check passed",
  待检查: "Unchecked",
  需要修改: "Changes needed",
  有改进建议: "Suggestions available",
  "正在处理，请稍候": "Processing, please wait",
  已达到合格目标: "Qualified target reached",
  "已达到搜索条目上限，搜索已停止": "Search item limit reached; search stopped",
  已完成设定搜索轮数: "Configured search rounds completed",
  搜索处理完成: "Search processing complete",
  "：已处理": ": processed ",
  "条，合格": " items, qualified ",
  "/ 目标": " / target ",
  "条。": " items.",
  搜索失败: "Search failed",
  "搜索未完成，请查看任务详情": "Search incomplete; check task details",
  "任务记录已保留，可从“最近任务”恢复。":
    "Task history is preserved. You can resume from Recent tasks.",
  知道了: "Got it",
  最近任务: "Recent tasks",
  岗位搜索: "Job search",
  "JD 分析": "JD analysis",
  简历生成: "Resume generation",
  资料导入: "Profile import",
  申请问题准备: "Application question preparation",
  "PDF 导出": "PDF export",
  追加一份额度并继续: "Add one allowance and continue",
  停止: "Stop",
  恢复: "Resume",
  关闭: "Close",
  请先登录: "Please sign in",
  "正在验证会话…": "Verifying session…",
  "把经历，带向下一站。": "Take your experience to the next step.",
  工作空间: "Workspace",
  用户资料: "Profile",
  当前工作: "Current work",
  已完成工作: "Completed work",
  用户管理: "User management",
  系统设置: "Settings",
  管理员: "Administrator",
  普通用户: "Standard user",
  "工作空间 /": "Workspace /",
  测试演示数据: "Demo data",
  已验证登录: "Signed in",
  关闭通知: "Dismiss notification",
  本地记录已保存: "Local record saved",
  "每一次申请，都留有记录": "Keep a record of every application",
  "材料准备与提交记录分开保存。这里的提交状态由你手动记录。":
    "Preparation materials and submission records are stored separately. You record submission status manually.",
  全部申请: "All applications",
  "申请准备，从一份专属简历开始": "Start preparing with a tailored resume",
  "进入简历工作台，准备申请问题和材料，完成外部提交后在这里留一份记录。":
    "Open the resume workspace to prepare questions and materials, then record the application here after submitting externally.",
  更新于: "Updated",
  继续准备: "Continue preparation",
  历史: "History",
  更正记录: "Correct record",
  标记已提交: "Mark submitted",
  更正本地提交记录: "Correct local submission record",
  "标记已提交（用户报告）": "Mark submitted (user reported)",
  "这里只保存本地记录，不会向招聘方发送任何内容。当前材料与答案将作为历史快照保留。":
    "This only saves a local record; nothing is sent to the employer. Current materials and answers are preserved as a historical snapshot.",
  实际提交时间: "Actual submission time",
  "申请编号 / 回执说明（可选）": "Application ID / receipt notes (optional)",
  "更正原因（必填）": "Correction reason (required)",
  "备注（可选）": "Notes (optional)",
  保存本地记录: "Save local record",
  不可变提交历史: "Immutable submission history",
  "尚无提交记录。": "No submission records yet.",
  用户标记提交: "User marked submitted",
  "每份完成的简历都保存在这里，可以随时下载。":
    "Every completed resume is saved here and available to download at any time.",
  "正在读取简历…": "Loading resumes…",
  生成好的简历会保存在这里: "Generated resumes will appear here",
  "完成第一份简历后，就可以在这里找到它。":
    "Once your first resume is complete, you can find it here.",
  的工作: "work",
  "下载 PDF": "Download PDF",
  "连接暂时中断，正在重新读取。已有岗位和选择会保留。":
    "Connection interrupted. Retrying; existing jobs and selections are preserved.",
  先告诉我们你的求职意愿: "Tell us your job preferences first",
  填写条件并开始搜索: "Set criteria and start searching",
  "正在读取搜索结果…": "Loading search results…",
  "已找到 ": "Found ",
  "本次找到 ": "Found ",
  " 个，目标 ": ", target ",
  " 个": " jobs",
  本次没有找到符合条件的岗位: "No matching jobs found",
  "正在搜索与评估，你可以先勾选感兴趣的岗位。":
    "Searching and evaluating. You can select jobs that interest you now.",
  "已提交选择，简历队列已经建立。":
    "Selection confirmed; the resume queue has been created.",
  "勾选想编写简历的岗位，再确认提交。":
    "Select jobs to write resumes for, then confirm.",
  "选择 ": "Select ",
  " 引用 ": " reference ",
  返回修改条件: "Edit search criteria",
  继续编写简历: "Continue writing resumes",
  已选择: "Selected",
  个岗位: "jobs",
  确认提交: "Confirm selection",
  "把每段经历，": "Take your experience",
  "带向下一站。": "to the next step.",
  "从求职意愿到专属简历，": "From job preferences to tailored resumes,",
  "在一个有据可循的流程里，做好下一次申请。":
    "prepare your next application with a fact-based workflow.",
  "求职意愿 / 岗位搜索与评估 / 简历编写与输出":
    "Preferences / Job search & evaluation / Resume writing & export",
  建立你的工作空间: "Set up your workspace",
  欢迎回来: "Welcome back",
  "创建第一位管理员。之后可在用户管理中添加账号。":
    "Create the first administrator. You can add accounts in User management later.",
  "登录后继续你的求职工作。": "Sign in to continue your job search.",
  显示名称: "Display name",
  用户名: "Username",
  密码: "Password",
  "密码至少 12 个字符。会话在 8 小时后过期。":
    "Passwords must have at least 12 characters. Sessions expire after 8 hours.",
  创建管理员并进入: "Create administrator and continue",
  登录: "Sign in",
  姓名: "Full name",
  邮箱: "Email",
  电话: "Phone",
  所在城市: "City",
  "GitHub URL（选填）": "GitHub URL (optional)",
  "LinkedIn URL（选填）": "LinkedIn URL (optional)",
  "个人资料有未保存修改，确定离开？":
    "You have unsaved profile changes. Leave anyway?",
  "已填入表单，请检查后保存个人资料":
    "Imported into the form. Review and save your profile.",
  "导入已停止，当前输入已保留":
    "Import stopped; your current input is preserved.",
  个人资料已保存: "Profile saved",
  "个人资料已保存，新增导入内容请再次保存":
    "Profile saved. Save again to include newly imported content.",
  "正在读取个人资料…": "Loading profile…",
  "写下你做过的事情，保存后即可用于简历。":
    "Describe your experience and save it for use in your resumes.",
  "保存中…": "Saving…",
  保存个人资料: "Save profile",
  基础信息: "Basic information",
  "版本 ": "Version ",
  尚未保存: "Not saved yet",
  从已有履历开始: "Start from an existing resume",
  "识别后直接填入表单，已有内容会保留。":
    "Extracted content fills the form without removing existing entries.",
  "选择 PDF / DOCX": "Choose PDF / DOCX",
  上传失败: "Upload failed",
  或粘贴文本: "Or paste text",
  履历文本: "Resume text",
  "粘贴简历、项目记录或经历描述…":
    "Paste a resume, project notes or experience descriptions…",
  导入资料: "Import profile",
  "正在上传…": "Uploading…",
  "正在识别履历…": "Extracting resume information…",
  "上次模型请求已发出但结果未知，重新请求可能计费。继续恢复导入？":
    "The last model request was sent but its result is unknown. Retrying may incur charges. Resume import?",
  恢复导入: "Resume import",
  "提取文字会发送给设置中的模型服务。扫描页先在本地识别；缺失的时间和经历不会补写。":
    "Extracted text is sent to the configured model service. Scanned pages are processed locally first; missing dates or experiences are not invented.",
  系统设置已保存: "Settings saved",
  "配置模型、搜索服务和账号安全。密钥只保存在服务端。":
    "Configure models, search and account security. Keys are stored only on the server.",
  "正在保存或验证配置，请稍候":
    "Saving or validating configuration, please wait",
  大模型配置: "Model configuration",
  "供应商：OpenAI · 生成与联网搜索共用密钥和模型":
    "Provider: OpenAI · Generation and web search share a key and model",
  模型名称: "Model name",
  "输入支持结构化输出和 web_search 的模型名称":
    "Enter a model that supports structured outputs and web_search",
  "已配置；留空保留原密钥": "Configured; leave blank to keep the existing key",
  尚未配置: "Not configured",
  "清除共用 OpenAI 密钥": "Clear shared OpenAI key",
  保存设置: "Save settings",
  测试大模型: "Test model",
  "配置尚未保存，请先保存再测试。":
    "Configuration not saved. Save before testing.",
  已保存配置的大模型测试通过: "Saved model configuration passed the test",
  "测试会调用所配置的模型，可能产生少量费用。相关资料仅在生成或导入时发送给该服务。":
    "Testing calls the configured model and may incur a small charge. Relevant data is sent only during generation or import.",
  如何配置大模型: "How to configure the model",
  "在 OpenAI 控制台建立 API Key，确认账号已启用 API 计费。":
    "Create an API key in the OpenAI console and make sure API billing is enabled.",
  "填写账号可用、同时支持 Responses 结构化输出与 web_search 的模型名称。":
    "Enter a model available to your account that supports Responses structured outputs and web_search.",
  "粘贴 API Key，保存后点击“测试大模型”。":
    "Paste the API key, save, and click “Test model”.",
  "分别通过“大模型测试”和“联网搜索测试”后，即可搜索岗位与生成材料。":
    "Pass both the model and web search tests before searching for jobs or generating materials.",
  "打开 OpenAI API 控制台": "Open OpenAI API console",
  "ChatGPT 订阅与 API 计费独立。联网搜索有工具调用费用及模型用量费用；无需另申请搜索密钥。":
    "ChatGPT subscriptions and API billing are separate. Web search incurs tool-call and model usage charges; no separate search key is needed.",
  "搜索服务：OpenAI 联网搜索（web_search）":
    "Search service: OpenAI web search (web_search)",
  "与大模型共用上方保存的 OpenAI API Key 和模型，无需单独申请搜索密钥。":
    "Uses the OpenAI API key and model saved above; no separate search key is needed.",
  "当前搜索模型：": "Current search model: ",
  已保存配置的联网搜索测试通过:
    "Saved web search configuration passed the test",
  "凭证已配置，需测试联网能力":
    "Credentials configured; web search needs testing",
  请先配置共用密钥和模型: "Configure the shared key and model first",
  "；返回 ": "; returned ",
  " 个岗位": " jobs",
  测试联网搜索: "Test web search",
  "联网测试会实际调用 OpenAI 搜索并产生相应用量。搜索仅发送岗位条件，不发送姓名、电话、邮箱或履历。一次请求内完成搜索、评估及引用关联校验。":
    "This test performs real OpenAI searches and incurs usage charges. Only job criteria are sent, not names, phone numbers, emails or resumes. Search, evaluation and citation validation occur in one request.",
  修改密码: "Change password",
  当前密码: "Current password",
  新密码: "New password",
  修改并重新登录: "Change password and sign in again",
  "用户已更新；角色、密码或启用状态变化后需重新登录":
    "User updated. Changes to role, password or account status require signing in again.",
  "管理员可建立账号、分配角色和停用访问。每个账号拥有独立的资料与工作记录。":
    "Administrators can create accounts, assign roles and disable access. Each account has separate profile and work records.",
  添加用户: "Add user",
  "当前账号：": "Current account: ",
  "你使用的是普通用户账号。用户管理需要管理员权限，可在系统设置修改自己的密码。":
    "You are using a standard account. User management requires administrator access. You can change your password in Settings.",
  用户: "User",
  角色: "Role",
  状态: "Status",
  操作: "Actions",
  启用: "Enable",
  停用: "Disable",
  "输入至少 12 个字符的新密码。重置后所有会话失效。":
    "Enter a new password of at least 12 characters. Resetting it invalidates all sessions.",
  重置密码: "Reset password",
  建立用户: "Create user",
  初始密码: "Initial password",
  用户已建立: "User created",
  "从意愿，到专属简历": "From preferences to tailored resumes",
  "新工作会停止当前未完成的简历。已有 PDF 会保留。继续？":
    "Starting new work will stop unfinished resumes. Existing PDFs will be kept. Continue?",
  新工作: "New work",
  工作流程: "Workflow",
  求职意愿: "Job preferences",
  岗位搜索与评估: "Job search & evaluation",
  简历编写与输出: "Resume writing & export",
  已完成: "Completed",
  进行中: "In progress",
  未开始: "Not started",
  "正在保存回答…": "Saving answers…",
  回答已保存: "Answers saved",
  "回答尚未保存，请保留输入并重试":
    "Answers not saved. Keep your input and try again.",
  "可以填写“没有”或“不清楚”，按你实际做过的事情回答即可。":
    "You may answer “None” or “Unknown”. Answer based on what you actually did.",
  "提交中…": "Submitting…",
  提交: "Submit",
  "连接暂时中断，正在重新读取。已保存的回答和文件会保留。":
    "Connection interrupted. Retrying; saved answers and files are preserved.",
  为你选择的岗位写简历: "Write resumes for your selected jobs",
  先在岗位搜索与评估中勾选岗位并确认提交:
    "Select and confirm jobs in Job search & evaluation first",
  "正在读取简历队列…": "Loading resume queue…",
  "逐岗补充，一份一份完成": "Complete each resume, one job at a time",
  "回答当前岗位的问题后，我们会生成 PDF，再自动开始下一项。":
    "Answer the current job’s questions and we will generate its PDF, then begin the next job automatically.",
  问题已回答: "Questions answered",
  回答问题: "Answer questions",
  "正在准备问题…": "Preparing questions…",
  生成简历: "Generate resume",
  "简历生成中…": "Generating resume…",
  "简历已完成，": "Resume complete, ",
  "完成啦^-^": "All done! ^-^",
};

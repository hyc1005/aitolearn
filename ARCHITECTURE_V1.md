# 智慧学伴 1.0 架构大纲

本文描述 2026-11-28 工作区的 1.0 工作基线，用于说明当前实现及边界，不代表已发布或完成真实教师验收。操作命令和功能说明见 [README.md](README.md)，后续任务和交接见 [HANDOFF.md](HANDOFF.md)。

## 目标与使用方式

智慧学伴是面向不同课程教师的 Windows 本机工作台。教师可导入学情表格、核对学生身份、查看课程成绩与评价、上传教学资料、使用学情对话，并审核学习建议。学科和年级不应默认限定；当前实现仍有旧赛题数据和数学专用变式能力，跨课程功能需继续验收。

应用通过浏览器访问本机 FastAPI 服务，也可通过 `scripts/agent_cli.py` 调用同一组业务 API。教师在涉及数据确认、资料发布和建议确认的步骤参与核对。模型使用 OpenAI 兼容接口，密钥从本机凭据库或既有环境配置读取。

## 应用与实例图

```mermaid
flowchart LR
    T["教师"] --> B["浏览器<br/>React 教师工作台"]
    T --> CLI["命令行 Agent CLI"]
    B -->|本机 HTTP| API["FastAPI API 进程"]
    CLI -->|本机 HTTP| API

    subgraph APP["API 进程中的业务能力"]
        API --> OLD["旧快照对话 Agent<br/>多种业务工具"]
        API --> NEW["课程对话 Agent<br/>课程范围工具与提案"]
        API --> IMP["课程导入与身份核对"]
        API --> ADV["课程建议<br/>生成、修改、终审、确认"]
    end

    OLD --> DB[("SQLite 本机数据库")]
    NEW --> DB
    IMP --> DB
    ADV --> DB
    DB <--> W["后台任务进程<br/>数据清洗、资料解析及课程建议任务"]
    W -. 按需启动 .-> OCR["OCR 子进程<br/>PaddleOCR"]
    API --> FILES[("本机文件<br/>资料、预览和日志")]
    W --> FILES
    OLD --> MODEL["外部模型服务<br/>OpenAI 兼容 API"]
    NEW --> MODEL
    ADV --> MODEL
    W --> MODEL
```

图中为逻辑关系。常规 `start.ps1` 启动一个 API 进程和一个后台任务进程；OCR 在需要时作为独立子进程运行。课程画像和课程对话的建议生成与终审由后台任务执行；旧同步建议 API 仍为兼容客户端保留。

## 数据与主要流程

- **旧快照路径**：从既有五类业务表清洗和确认快照；提供指标画像、原始作答、资料检索、建议、任务和部分正式导出。指标统计与相关历史功能依赖原有数据结构。
- **课程数据路径**：按课程、班级和学生管理成绩与教师评价，支持 CSV 和多工作表 XLSX、横向题目列、可选满分、身份核对、导入预览及批次回收恢复。原始文件及映射保存在 SQLite；课程记录、建议与旧快照使用同一数据库中的不同结构。
- **课程对话与建议**：课程 Agent 支持发现课程、学生与活动、查询导入进度和分页记录，以及建议读取与教师确认提案。查询受当前课程和所选学生约束；建议生成最多使用 100 条记录并标记截断。生成和终审运行在后台任务，确认与正式导出检查数据及修订版本。
- **教学资料**：文档解析优先使用文字层，扫描页和图片按配置使用 OCR；资料需教师校对发布。旧快照 Agent 可检索已发布资料，课程 Agent 当前没有资料检索工具。
- **持久化**：SQLite 位于 `var/`，其中既有通用 `records` 存储，也有课程关系表、查询索引和全文检索索引。上传资料、预览、日志及部分衍生文件位于 `var/`；课程导入原件及预览保存在 SQLite。`var/`、赛题原件、虚拟环境和密钥文件不进入 Git。

## 当前边界

- 这是单机工作台，课程数据支持课程隔离，但尚无多教师登录与权限系统。
- 课程 Agent 可查询导入预览与批次、发起建议提案；文件选择、身份核对与确认仍由教师完成。课程资料检索和批次管理尚未接入 Agent。
- 可选导入活动日期、题目内容和课程指标；旧记录可能缺失，缺日期时不能推断趋势。
- 模型给出的分析和终审需要教师判断；当前课程 Agent 的模型回答没有旧路径同等的引用校验能力。
- 隔离浏览器已验证主要课程流程与模拟模型失败恢复；测试覆盖边界见交接文档。合成数据真实模型验证不代表真实教师教学质量验收。

## 关键位置

- `backend/main.py`、`backend/jobs.py`：API 入口和后台任务。
- `backend/course_data.py`、`backend/course_agent.py`、`backend/course_advice.py`：课程数据、课程 Agent 和课程建议。
- `backend/chat_agent.py`、`backend/snapshots.py`、`backend/student_query.py`：旧快照 Agent、快照和查询。
- `backend/materials.py`、`backend/search.py`、`ocr_worker/`：资料解析、检索与 OCR。
- `frontend/src/main.tsx`、`LearningChat.tsx`、`CourseImport.tsx`、`CourseProfile.tsx`：主要教师界面。

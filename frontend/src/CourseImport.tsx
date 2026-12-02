import React, { useEffect, useState } from 'react'
import { Alert, Button, Card, Input, Select, Space, Steps, Table, Typography, message } from 'antd'

type Row = Record<string, any>
const labels: Record<string, string> = { student_id: '学号', student_name: '姓名', score: '得分', maximum: '满分', question: '题号', activity: '活动', comment: '评价', activity_date: '活动日期', question_text: '题目内容', indicator: '课程指标' }
async function api(path: string, options?: RequestInit) {
  const response = await fetch('/api/course-data' + path, options)
  const body = await response.json()
  if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : '操作失败')
  return body
}
type ImportProps = {initialCourse?: string; initialPreview?: string; clearPreview?: () => void; onImported?: (course: string, className: string, destination: string) => void}

export function CourseImport(props: ImportProps) {
  const [course, setCourse] = useState(props.initialCourse || '')
  return <CourseImportForm key={course} {...props} course={course} setCourse={setCourse} />
}

function CourseImportForm({initialCourse, initialPreview, clearPreview, onImported, course, setCourse}: ImportProps & {course: string; setCourse: (id: string) => void}) {
  const [courses, setCourses] = useState<Row[]>([])
  const [name, setName] = useState(''), [className, setClassName] = useState('')
  const [step, setStep] = useState(0)
  const [completed, setCompleted] = useState<Row>()
  const [file, setFile] = useState<File>(), [preview, setPreview] = useState<Row>()
  const [sheets, setSheets] = useState<Row[]>([]), [choices, setChoices] = useState<Row>({})
  const [records, setRecords] = useState<Row[]>([]), [batches, setBatches] = useState<Row[]>([]), [previews, setPreviews] = useState<Row[]>([]), [busy, setBusy] = useState(false)
  async function run(fn: () => Promise<void>) { setBusy(true); try { await fn() } catch (error) { message.error((error as Error).message) } finally { setBusy(false) } }
  async function refresh() {
    setCourses(await api('/courses'))
    if (course) { setRecords(await api('/courses/' + course + '/records')); setBatches(await api('/courses/' + course + '/batches')); setPreviews(await api('/courses/' + course + '/import-previews')) }
  }
  useEffect(() => { void refresh().catch(error => message.error(error.message)) }, [course])
  useEffect(() => {
    if (!initialCourse || initialCourse !== course || !initialPreview) return
    let active = true
    void api('/courses/' + encodeURIComponent(initialCourse) + '/import-previews/' + encodeURIComponent(initialPreview)).then(saved => {
      if (!active) return
      setFile(undefined); setClassName(saved.class_name); setSheets(saved.sheets)
      setPreview({...saved, className:saved.class_name, course:initialCourse}); setChoices(saved.saved_choices || {}); setStep(2); clearPreview?.()
    }).catch(error => { if (active) message.error(error.message) })
    return () => { active = false }
  }, [initialCourse, initialPreview])
  async function inspect(next?: Row[]) {
    if (!file && (!next || !preview?.id)) return
    if (!next) {
      if (!file) return
      const form = new FormData(); form.append('file', file)
      const result = await api('/inspect-workbook', {method:'POST', body:form})
      setSheets(result.sheets.map((sheet: Row) => ({...sheet, enabled:true, wide_columns:[], wide_maximums:{}, activity:''})))
      setPreview(undefined); setChoices({}); setStep(1); return
    }
    const config = {sheets: next.filter(sheet => sheet.enabled).map(({sheet, mapping, wide_columns, wide_maximums, activity}) => ({sheet, mapping, wide_columns, wide_maximums, activity}))}
    const form = new FormData(); if (file) form.append('file', file); form.append('config', JSON.stringify(config)); form.append('class_name', className)
    const path = '/courses/' + encodeURIComponent(course) + '/import-previews' + (!file && preview?.id ? '/' + encodeURIComponent(preview.id) + '/repreview' : '')
    const result = await api(path, {method:'POST', body:form})
    setPreview({...result, filename:file?.name || preview?.filename, config, className, course}); setChoices({}); setStep(2); await refresh()
  }
  const pendingIdentities = preview?.identities.filter((row: Row) => row.candidates.length && !choices[row.key]).length || 0
  function issueList(issues: Row[]) {
    return <ul className="import-issues">{issues.map((issue, index) =>
      <li key={index}><strong>{issue.sheet || 'CSV'} · 第 {issue.line} 行</strong> {issue.reason}</li>
    )}</ul>
  }
  return <Card title="课程数据导入" className="course-import">
    <Steps current={step} items={[{title:'选择文件'},{title:'核对映射'},{title:'确认导入'}]} />
    <Alert type="info" showIcon title="课程数据" description="支持 CSV 和多工作表 XLSX，核对映射后可在课程画像与对话中使用。" />
    <Space wrap className="spaced">
      <Select aria-label="课程" disabled={busy} placeholder="选择课程" value={course || undefined} style={{minWidth: 180}} options={courses.map(c => ({ value: c.id, label: c.name }))} onChange={setCourse} />
      <Input aria-label="新课程名称" placeholder="新课程名称" value={name} onChange={e => setName(e.target.value)} style={{width: 160}} />
      <Button loading={busy} onClick={() => run(async () => {
        const created = await api('/courses', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({name})})
        setCourse(created.id)
      })}>创建课程</Button>
      <Input aria-label="班级" placeholder="班级名称" value={className} onChange={e => setClassName(e.target.value)} style={{width:160}} />
    </Space>
    <div className="spaced"><input aria-label="选择学情表格" type="file" accept=".csv,.xlsx" disabled={busy} onChange={e => {setCompleted(undefined); setStep(0); setFile(e.target.files?.[0]); setPreview(undefined); setSheets([])}} />
      <Button loading={busy} disabled={!file} onClick={() => run(() => inspect())}>预览</Button></div>
    {step >= 1 && sheets.map((sheet, index) => <Card size="small" key={sheet.sheet} title={sheet.sheet || 'CSV'} className="spaced">
      <label><input type="checkbox" checked={sheet.enabled} onChange={e => setSheets(current => current.map((item, i) => i === index ? {...item, enabled:e.target.checked} : item))} /> 导入此表</label>
      {sheet.enabled && <><Space wrap>{Object.entries(labels).map(([key, label]) => <label key={key}>{label} <Select allowClear value={sheet.mapping[key]} style={{width:140}} placeholder="未映射" options={sheet.headers.filter(Boolean).map((h: string) => ({label:h,value:h}))} onChange={value => setSheets(current => current.map((item, i) => {if (i !== index) return item; const mapping={...item.mapping}; if (value) mapping[key]=value; else delete mapping[key]; return {...item, mapping}}))} /></label>)}</Space>
      <div className="spaced">横向题目列 <Select mode="multiple" aria-label={(sheet.sheet || 'CSV') + '横向题目列'} value={sheet.wide_columns} style={{minWidth:240}} options={sheet.headers.filter(Boolean).map((h: string) => ({label:h,value:h}))} onChange={value => setSheets(current => current.map((item, i) => i === index ? {...item, wide_columns:value, wide_maximums:Object.fromEntries(Object.entries(item.wide_maximums).filter(([key]) => value.includes(key)))} : item))} /></div>
      <Space wrap><Input placeholder="默认活动名称（可选）" value={sheet.activity} onChange={e => setSheets(current => current.map((item,i) => i === index ? {...item,activity:e.target.value} : item))} />
        {sheet.wide_columns.map((column: string) => <Input key={column} aria-label={column + '满分'} placeholder={column + '满分（可选）'} value={sheet.wide_maximums[column] || ''} onChange={e => setSheets(current => current.map((item,i) => i === index ? {...item,wide_maximums:{...item.wide_maximums,[column]:e.target.value}} : item))} />)}</Space>
      <Button loading={busy} onClick={() => run(async () => {const result = await api('/suggest-mapping', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({headers:sheet.headers})}); setSheets(current => current.map((item,i) => i === index ? {...item,mapping:result.mapping} : item))})}>模型建议列映射</Button></>}
    </Card>)}
    {step >= 1 && !!sheets.length && <Button loading={busy} disabled={!course || !className.trim()} onClick={() => run(() => inspect(sheets))}>生成导入预览</Button>}
    {step === 2 && preview && <>
      <Typography.Title level={5}>核对预览</Typography.Title>
      <p>{[preview.filename, preview.className].filter(Boolean).join(' · ')}</p>
      {!!preview.missing.length && <Alert type="warning" title={'缺少映射：' + preview.missing.map((m: Row) => (m.sheet || 'CSV') + ' ' + m.fields.join('、')).join('；')} />}
      {!!preview.issues.length && <Alert type="error" title={`共 ${preview.issues.length} 条导入异常`} description={<>
        {issueList(preview.issues.slice(0, 10))}
        {preview.issues.length > 10 && <details key={preview.id}><summary>查看其余 {preview.issues.length - 10} 条异常</summary>
          {issueList(preview.issues.slice(10))}
        </details>}
      </>} />}
      <Typography.Paragraph>可导入 {preview.valid_count} 条记录，预览前 100 条。</Typography.Paragraph>
      <Table<Row> size="small" rowKey={(_, i) => String(i)} dataSource={preview.rows} pagination={false} scroll={{x:true}} columns={[
        {title:'工作表',dataIndex:'sheet'}, {title:'行',dataIndex:'line'}, {title:'学号',dataIndex:'student_id'}, {title:'姓名',dataIndex:'student_name'}, {title:'题号',dataIndex:'question'}, {title:'日期',dataIndex:'activity_date'}, {title:'题目内容',dataIndex:'question_text'}, {title:'课程指标',dataIndex:'indicator'}, {title:'得分',dataIndex:'score'}, {title:'评价',dataIndex:'comment'}]} />
      <Typography.Title level={5}>核对学生身份</Typography.Title>
      <p>{preview.className} · 还有 {pendingIdentities} 项身份待核对</p>
      <Table<Row> scroll={{x:600}} rowKey="key" size="small" dataSource={preview.identities} columns={[
        {title:'工作表',dataIndex:'sheet'}, {title:'行',dataIndex:'line'}, {title:'学号',dataIndex:'student_id'}, {title:'姓名',dataIndex:'student_name'},
        {title:'身份',render: (_, row) => <Select aria-label={(row.sheet || 'CSV') + '第' + row.line + '行学生身份'} style={{minWidth:220}} value={choices[row.key]} placeholder={row.candidates.length ? '请选择或核对' : '默认新建'} options={[...row.candidates.map((candidate: Row) => ({value:candidate.id,label:(candidate.name || '未填写姓名') + ' · ' + (candidate.external_id || ('校内记录 ' + candidate.id))})), {value:'new',label:'新建学生'}]} onChange={value => setChoices(current => ({...current,[row.key]:value}))} /> }]} />
      <Button className="spaced" type="primary" loading={busy} disabled={!course || preview.course !== course || preview.className !== className || !!preview.missing.length || !!preview.issues.length || !preview.valid_count || JSON.stringify(preview.config.sheets) !== JSON.stringify(sheets.filter(s => s.enabled).map(({sheet,mapping,wide_columns,wide_maximums,activity}) => ({sheet,mapping,wide_columns,wide_maximums,activity}))) || pendingIdentities > 0} onClick={() => run(async () => {
        const result = await api('/courses/' + encodeURIComponent(course) + '/import-previews/' + encodeURIComponent(preview.id) + '/confirm', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({identities:choices})})
        message.success(`已导入 ${result.count} 条记录`); setCompleted({course, className, count:result.count}); setPreview(undefined); setStep(0); await refresh()
      })}>确认导入</Button>
    </>}
    {completed && <Alert className="spaced" type="success" title={`已导入 ${completed.className} · ${completed.count} 条记录`} action={<Space wrap><Button onClick={() => onImported?.(completed.course, completed.className, 'student')}>查看学情</Button><Button type="primary" onClick={() => onImported?.(completed.course, completed.className, 'chat')}>开始对话</Button></Space>} />}
    {course && <><Typography.Title level={5}>保存的导入预览</Typography.Title><Table<Row> scroll={{x:true}} rowKey="id" size="small" dataSource={previews} columns={[
      {title:'文件',dataIndex:'filename'}, {title:'班级',dataIndex:'class_name'}, {title:'有效记录',dataIndex:'valid_count'}, {title:'异常',dataIndex:'issue_count'}, {title:'缺失映射',dataIndex:'missing_count'}, {title:'状态',render:(_,r) => r.state === 'imported' ? '已导入' : '待核对'},
      {title:'操作',render:(_,r) => r.state !== 'imported' && <Button onClick={() => run(async () => {const saved = await api('/courses/' + encodeURIComponent(course) + '/import-previews/' + encodeURIComponent(r.id)); setFile(undefined); setClassName(saved.class_name); setSheets(saved.sheets); setPreview({...saved, className:saved.class_name, course}); setChoices(saved.saved_choices || {}); setStep(2)})}>继续核对</Button>}]} />
      <Typography.Title level={5}>导入批次</Typography.Title><Table<Row> scroll={{x:true}} rowKey="id" size="small" dataSource={batches} pagination={false} columns={[
      {title:'文件',dataIndex:'filename'}, {title:'班级',dataIndex:'class_name'}, {title:'记录数',dataIndex:'count'}, {title:'状态',render: (_, r) => r.deleted ? '回收站' : '可用'},
      {title:'操作',render: (_, r) => <Button loading={busy} onClick={() => run(async () => {await api('/batches/' + r.id + '/' + (r.deleted ? 'restore' : 'trash'), {method:'POST'}); await refresh()})}>{r.deleted ? '恢复' : '移入回收站'}</Button>}]} />
      <Typography.Title level={5}>课程记录</Typography.Title><Table<Row> scroll={{x:true}} rowKey="id" size="small" dataSource={records} columns={[
        {title:'班级',dataIndex:'class_name'}, {title:'学号',dataIndex:'external_id'}, {title:'姓名',dataIndex:'student_name'}, {title:'活动',dataIndex:'activity'}, {title:'题号',dataIndex:'question'}, {title:'日期',dataIndex:'activity_date'}, {title:'题目内容',dataIndex:'question_text'}, {title:'课程指标',dataIndex:'indicator'}, {title:'得分',dataIndex:'score'}, {title:'满分',dataIndex:'maximum'}, {title:'评价',dataIndex:'comment'}]} />
    </>}
  </Card>
}

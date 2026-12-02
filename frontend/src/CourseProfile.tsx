import React, { useEffect, useState } from 'react'
import { Alert, Button, Card, Input, Select, Space, Table, message } from 'antd'

type Row = Record<string, any>
type Props = { api: (path: string, options?: RequestInit) => Promise<any>; course: string; setCourse: (value: string) => void; student: string; setStudent: (value: string) => void; adviceId?: string; clearAdviceId?: () => void }
export function CourseProfile({api, course, setCourse, student, setStudent, adviceId, clearAdviceId}: Props) {
  const [courses, setCourses] = useState<Row[]>([])
  const [data, setData] = useState<Row>()
  const [recordPage, setRecordPage] = useState<Row>()
  const [pageNumber, setPageNumber] = useState(1)
  const [pageVersion, setPageVersion] = useState('')
  const [error, setError] = useState('')
  const [advice, setAdvice] = useState<Row>()
  const [adviceItems, setAdviceItems] = useState<Row[]>([])
  const [text, setText] = useState<Row>()
  const [busy, setBusy] = useState(false)
  const [task, setTask] = useState<Row>()
  const [className, setClassName] = useState('')
  const [studentVersion, setStudentVersion] = useState('')
  const [activity, setActivity] = useState('')
  useEffect(() => { void api('/course-data/courses').then(setCourses).catch(e => setError(e.message)) }, [])
  useEffect(() => {
    setStudentVersion(''); setData(undefined)
    setAdvice(undefined); setText(undefined); setTask(undefined); setAdviceItems([])
    setClassName(''); setActivity('')
    if (!course) return
    let current = true
    void api('/course-data/courses/' + encodeURIComponent(course) + '/filters')
      .then(result => { if (current) { setData(result); setError('') } }).catch(e => { if (current) setError(e.message) })
    return () => { current = false }
  }, [course, student])
  useEffect(() => { setPageNumber(1); setPageVersion(''); setRecordPage(undefined) }, [course, student, className, activity])
  useEffect(() => {
    if (!course) return
    let active = true
    const params = new URLSearchParams({student_id:student, class_name:className, activity, offset:String((pageNumber - 1) * 50), limit:'50'})
    if (pageNumber > 1 && pageVersion) params.set('version', pageVersion)
    void api('/course-data/courses/' + encodeURIComponent(course) + '/record-page?' + params).then(result => {
      if (!active) return
      if (student && !className && !activity) setStudentVersion(result.version)
      setRecordPage(result)
      if (pageNumber === 1) setPageVersion(result.version)
      setError('')
    }).catch(e => {
      if (!active) return
      if (e.status === 409) { setPageNumber(1); setPageVersion(''); setRecordPage(undefined); setError('课程记录已变化，已回到第一页') }
      else setError(e.message)
    })
    return () => { active = false }
  }, [api, course, student, className, activity, pageNumber])
  useEffect(() => {
    if (!course || !student) return
    let current = true
    void api('/course-data/courses/' + encodeURIComponent(course) + '/advice?student_id=' + encodeURIComponent(student)).then(items => {
      if (!current) return
      setAdviceItems(items)
      const selected = adviceId ? items.find((item: Row) => item.id === adviceId) : items[0]
      setAdvice(selected)
      setText(selected?.text)
      if (adviceId && !selected) message.warning('所选建议已不可用，请重新选择')
      clearAdviceId?.()
    }).catch(e => { if (current) setError(e.message) })
    return () => { current = false }
  }, [course, student])
  async function action(fn: () => Promise<Row>) {
    setBusy(true)
    try { const result = await fn(); setAdvice(result); setText(result.text); setAdviceItems(items => items.map(item => item.id === result.id ? result : item)); setError('') }
    catch (e) { message.error((e as Error).message) }
    finally { setBusy(false) }
  }
  async function queueTask(path: string, body: Row) {
    setBusy(true)
    try {
      const job = await api(path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)})
      setTask(job)
    } catch (e) { message.error((e as Error).message) }
    finally { setBusy(false) }
  }
  useEffect(() => {
    if (!task || !['queued','running'].includes(task.state)) return
    let active = true
    const timer = setTimeout(() => { void api('/chat/tasks/' + encodeURIComponent(task.id)).then(async status => {
      if (!active) return
      if (status.state === 'done') {
        const items = await api('/course-data/courses/' + encodeURIComponent(course) + '/advice?student_id=' + encodeURIComponent(student))
        if (!active) return
        setAdviceItems(items)
        if (items.length) { const item = items.find((x: Row) => x.id === status.result?.advice_id) || items[0]; setAdvice(item); setText(item.text) }
      }
      if (active) setTask({...task, ...status})
    }).catch(e => { if (active) setTask({...task, state:'failed', error:e.message}) }) }, 1200)
    return () => { active = false; clearTimeout(timer) }
  }, [task, course, student])
  async function downloadExport() {
    try {
      const result = await api('/course-data/courses/' + encodeURIComponent(course) + '/advice-export' + (student ? '?student_id=' + encodeURIComponent(student) : ''))
      const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], {type:'application/json'}))
      const link = document.createElement('a'); link.href = url; link.download = 'course-advice.json'; link.click(); URL.revokeObjectURL(url)
      if (result.excluded_stale_or_invalid) message.warning(`已排除 ${result.excluded_stale_or_invalid} 条过期或无效成果`)
    } catch (e) { message.error((e as Error).message) }
  }
  const canChangeScope = () => !advice || JSON.stringify(text) === JSON.stringify(advice.text) || window.confirm('建议有未保存的修改，是否放弃并切换？')
  const json = (method: string, body: Row) => ({method, headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)})
  const selectedStudent = data?.students.find((item: Row) => item.id === student)
  const scope = [courses.find(item => item.id === course)?.name, selectedStudent?.class_name,
    selectedStudent?.name, selectedStudent?.external_id].filter(Boolean).join(' · ')
  const stateLabels: Record<string, string> = {draft:'待审核', reviewed:'待教师确认', revision:'需修订', confirmed:'已确认'}
  const staleAdvice = Boolean(advice && studentVersion && advice.data_version !== studentVersion)
  return <Card title="课程学生记录" className="spaced course-profile">
    <Space wrap><Select aria-label="课程画像选择课程" disabled={busy} placeholder="选择课程" allowClear value={course || undefined} style={{width:200}} options={courses.map(c => ({value:c.id,label:c.name}))} onChange={value => {if (canChangeScope()) {setCourse(value || ''); setStudent('')}}} />
      <Select aria-label="课程画像选择学生" disabled={busy} placeholder="选择学生" allowClear showSearch optionFilterProp="label" value={student || undefined} style={{width:240}} options={(data?.students || []).map((s: Row) => ({value:s.id,label:[s.class_name,s.name,s.external_id].filter(Boolean).join(' · ')}))} onChange={value => {if (canChangeScope()) setStudent(value || '')}} /></Space>
    {error && <Alert className="spaced" type="error" title={error} />}
    {data && <Space wrap className="spaced"><Select aria-label="课程记录班级筛选" allowClear placeholder="全部班级" style={{width:160}} value={className || undefined} options={data.classes.map((name: string) => ({value:name,label:name}))} onChange={value => setClassName(value || '')} />
      <Select aria-label="课程记录活动筛选" allowClear placeholder="全部活动" style={{width:160}} value={activity || undefined} options={data.activities.map((name: string) => ({value:name,label:name}))} onChange={value => setActivity(value || '')} /></Space>}
    {recordPage && <Table<Row> className="spaced" rowKey="id" size="small" pagination={{current:pageNumber,pageSize:50,total:recordPage.count,showSizeChanger:false,onChange:setPageNumber}} dataSource={recordPage.records} scroll={{x:true}} columns={[
      {title:'班级',dataIndex:'class_name'}, {title:'学生',render:(_,r) => r.student_name || r.external_id}, {title:'活动',dataIndex:'activity'}, {title:'活动日期',dataIndex:'activity_date',render:value => value || '未提供'},
      {title:'类型',render:(_,r) => ({total:'总分',question:'题目',comment:'评价'} as Row)[r.kind] || r.kind}, {title:'题目',dataIndex:'question'}, {title:'题目内容',dataIndex:'question_text',render:value => value || '未提供'}, {title:'课程指标',dataIndex:'indicator',render:value => value || '未提供'},
      {title:'得分',dataIndex:'score',render:value => value ?? '—'}, {title:'满分',dataIndex:'maximum',render:value => value ?? '—'},
      {title:'评价',dataIndex:'comment'}, {title:'来源',render:(_,r) => [r.filename,r.sheet,'第 ' + r.line + ' 行'].filter(Boolean).join(' · ')}]} />}
    {course && <div className="spaced"><p>导出范围 · {scope}{!student && ' · 全部学生'}</p><Button onClick={() => void downloadExport()}>导出已确认课程建议</Button></div>}
    {course && student && <Card className="spaced" size="small" title="学习建议">
      <p>{scope}</p>
      <Button loading={busy} onClick={() => void queueTask('/course-data/courses/' + encodeURIComponent(course) + '/advice-jobs', {student_id:student})}>生成观察与建议</Button>
      {task && <Alert className="spaced" type={task.state === 'failed' ? 'error' : 'info'} title={'课程建议任务：' + ({queued:'排队中',running:'执行中',done:'已完成',failed:'失败',stopped:'已停止'} as Row)[task.state]} description={task.error} action={task.state === 'failed' ? <Button onClick={() => void api('/jobs/' + task.id + '/retry', {method:'POST'}).then(value => setTask(value)).catch(e => message.error(e.message))}>重试</Button> : undefined} />}
      {adviceItems.length > 1 && <Select aria-label="选择课程建议" className="spaced" value={advice?.id} style={{minWidth:240}} options={adviceItems.map(item => ({value:item.id,label:`版本 ${item.revision} · ${stateLabels[item.state] || item.state} · ${new Date(item.created * 1000).toLocaleString()}`}))} onChange={id => { if (!canChangeScope()) return; const item = adviceItems.find(value => value.id === id); if (item) { setAdvice(item); setText(item.text) } }} />}
      {advice && text && <>
        <p>版本 {advice.revision} · 状态 {stateLabels[advice.state]}</p>
        {staleAdvice && <Alert type="warning" title="课程记录已变化，需重新核对" description="请根据当前记录重新生成建议。此版本不会进入正式导出。" />}
        {(['observation','suggestion','limitations'] as const).map((key, index) => <div key={key} className="spaced">
          <label>{['学情观察','学习建议','数据限制'][index]}<Input.TextArea aria-label={['学情观察','学习建议','数据限制'][index]} value={text[key]} disabled={staleAdvice || advice.state === 'confirmed'} onChange={e => setText({...text, [key]:e.target.value})} autoSize={{minRows:2}} /></label>
        </div>)}
        {advice.review && <Alert type={advice.review.decision === 'pass' ? 'success' : 'warning'} title={'终审：' + advice.review.explanation} />}
        <Space wrap className="spaced">
          <Button loading={busy} disabled={staleAdvice || advice.state === 'confirmed' || JSON.stringify(text) === JSON.stringify(advice.text)} onClick={() => action(() => api('/course-data/advice/' + advice.id, json('PUT', {...text, revision:advice.revision})))}>保存修改</Button>
          <Button loading={busy} disabled={staleAdvice || advice.state === 'confirmed' || JSON.stringify(text) !== JSON.stringify(advice.text)} onClick={() => void queueTask('/course-data/courses/' + encodeURIComponent(course) + '/advice/' + advice.id + '/review-jobs', {revision:advice.revision})}>提交终审</Button>
          <Button type="primary" loading={busy} disabled={staleAdvice || advice.state !== 'reviewed' || JSON.stringify(text) !== JSON.stringify(advice.text)} onClick={() => action(() => api('/course-data/advice/' + advice.id + '/confirm', json('POST', {revision:advice.revision})))}>教师确认</Button>
        </Space>
      </>}
    </Card>}
  </Card>
}

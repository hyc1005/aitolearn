import React, {useEffect, useState} from 'react'
import {Alert, Button, Empty, Select, Space, Table, Typography} from 'antd'

type Row = Record<string, any>
type Props = {api: (path: string, options?: RequestInit) => Promise<any>; course: string; setCourse: (id: string) => void; open: (page: string) => void; setStudent: (id: string) => void; setAdviceId: (id: string) => void; setPreviewId: (id: string) => void}

export function CourseDashboard({api, course, setCourse, setStudent, setAdviceId, setPreviewId, open}: Props) {
  const [courses, setCourses] = useState<Row[]>([])
  const [previews, setPreviews] = useState<Row[]>([])
  const [items, setItems] = useState<Row[]>([])
  const [failedTasks, setFailedTasks] = useState<Row[]>([])
  const [total, setTotal] = useState(0)
  const [exportable, setExportable] = useState(0)
  const [status, setStatus] = useState('')
  const [offset, setOffset] = useState(0)
  const [error, setError] = useState('')
  const [loadedQuery, setLoadedQuery] = useState('')
  const [failedQuery, setFailedQuery] = useState('')
  const [retry, setRetry] = useState(0)
  const query = JSON.stringify([course, status, offset, retry])
  useEffect(() => { void api('/course-data/courses').then(setCourses).catch(e => setError(e.message)) }, [api])
  useEffect(() => {
    let active = true
    setLoadedQuery(''); setFailedQuery(''); setError('')
    if (course) {
      const base = '/course-data/courses/' + encodeURIComponent(course)
      void Promise.all([api(base + '/import-previews'), api(base + '/advice-worklist?' + new URLSearchParams({state:status, offset:String(offset), limit:'20'})), api('/jobs')]).then(([pending, advice, jobs]) => {
        if (active) { setLoadedQuery(query); setPreviews(pending.filter((p: Row) => p.state !== 'imported')); setItems(advice.items); setTotal(advice.count); setExportable(advice.exportable_count); setFailedTasks(jobs.filter((job: Row) => job.payload?.course_id === course && job.state === 'failed')) }
      }).catch(e => { if (active) { setFailedQuery(query); setError(e.message) } })
    }
    return () => { active = false }
  }, [api, course, status, offset, query])
  return <section className="course-dashboard">
    <Space wrap><Select aria-label="工作台选择课程" placeholder="选择课程" value={course || undefined} style={{minWidth: 220}} options={courses.map(item => ({value:item.id, label:item.name}))} onChange={value => {setOffset(0); setCourse(value); setStudent(''); setAdviceId(''); setPreviewId('')}} />
      <Button type="primary" onClick={() => open('import')}>导入课程数据</Button>
      {course && <Button onClick={() => open('student')}>查看学情与建议</Button>}</Space>
    {error && <Alert className="spaced" type="error" title={error} action={failedQuery === query && <Button onClick={() => setRetry(value => value + 1)}>重新加载</Button>} />}
    {!course ? <Empty description="选择课程后查看待办" /> : failedQuery === query ? null : loadedQuery !== query ? <p role="status">正在加载课程待办…</p> : <>
      <Typography.Title level={4}>待核对导入</Typography.Title>
      {previews.length ? <Table<Row> size="small" rowKey="id" scroll={{x:true}} pagination={false} dataSource={previews} columns={[
        {title:'文件',dataIndex:'filename'}, {title:'班级',dataIndex:'class_name'},
        {title:'异常',dataIndex:'issue_count'}, {title:'操作',render: (_, row) => <Button onClick={() => {setPreviewId(row.id); open('import')}}>继续核对</Button>}
      ]} /> : <Typography.Text type="secondary">暂无待核对导入</Typography.Text>}
      {failedTasks.length > 0 && <><Typography.Title level={4}>失败任务</Typography.Title>{failedTasks.map(job => <Alert key={job.id} className="spaced" type="error" title={job.error || '任务失败'} action={<Button onClick={() => { void api('/jobs/' + encodeURIComponent(job.id) + '/retry', {method:'POST'}).then(() => { setFailedTasks(current => current.filter(item => item.id !== job.id)); setStudent(job.payload.student_id); open('student') }).catch(e => setError(e.message)) }}>重试</Button>} />)}</>}
      <Typography.Title level={4}>学习建议</Typography.Title>
      <Typography.Paragraph>当前可导出 {exportable} 条已确认建议</Typography.Paragraph>
      <Select aria-label="建议状态筛选" allowClear placeholder="全部状态" value={status || undefined} style={{width:160}} options={[{value:'draft',label:'待审核'},{value:'reviewed',label:'待教师确认'},{value:'revision',label:'需修订'},{value:'confirmed',label:'已确认'}]} onChange={value => {setStatus(value || ''); setOffset(0)}} />
      <Table<Row> size="small" rowKey="id" scroll={{x:true}} dataSource={items} pagination={{current: Math.floor(offset / 20) + 1, pageSize:20, showSizeChanger:false, total, onChange:page => setOffset((page - 1) * 20)}} columns={[
        {title:'班级',render:(_, row) => row.student?.class_name || '—'},
        {title:'学生',render:(_, row) => row.student ? [row.student.name, row.student.external_id].filter(Boolean).join(' · ') : '记录已不可用'},
        {title:'状态',render:(_, row) => !row.student ? '记录已变化，需重新核对' : ({draft:'待审核',reviewed:'待教师确认',revision:'需修订',confirmed:'已确认'} as Row)[row.state] || row.state},
        {title:'操作',render:(_, row) => <Button disabled={!row.student} onClick={() => {setAdviceId(row.id); setStudent(row.student_id); open('student')}}>查看</Button>}
      ]} />
    </>}
  </section>
}

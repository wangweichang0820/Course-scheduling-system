import axios from 'axios'
import { useAuthStore } from '@/stores/auth'
import { notifySheetsChanged } from '@/utils/sheetSync'

const http = axios.create({ baseURL: '/api', timeout: 120000 })

http.interceptors.request.use((config) => {
  const store = useAuthStore()
  if (store.token) config.headers.Authorization = `Bearer ${store.token}`
  return config
})

http.interceptors.response.use(
  // blob 下载需要响应头里的文件名，不能只返回 data
  (res) => {
    const sheetIds = res.data?.merged_sync?.sheet_ids
    if (sheetIds?.length) notifySheetsChanged(sheetIds)
    return res.config.responseType === 'blob' ? res : res.data
  },
  (err) => {
    const status = err.response?.status
    const detail = err.response?.data?.detail
    if (status === 401) {
      const store = useAuthStore()
      store.logout()
      window.location.hash = '#/login'
    }
    const msg = typeof detail === 'string' ? detail : detail?.[0]?.msg || err.message
    const error = new Error(msg || '请求失败')
    error.status = status
    error.detail = detail
    error.response = err.response
    return Promise.reject(error)
  }
)

/** 实体 key -> 后端路径（与后端 records.ENTITY_REGISTRY 一一对应） */
export const ENTITY_PATH = {
  semester: 'semesters',
  classroom: 'classrooms',
  teacher: 'teachers',
  course: 'courses',
  campus: 'campuses',
  building: 'buildings',
  venue: 'venues',
  teaching_task: 'teaching-tasks',
  holiday: 'holidays',
  student: 'students',
  schedule_time_profile: 'schedule-time-profiles'
}

export const ENTITY_LABEL = {
  semester: '学年学期',
  classroom: '班级',
  teacher: '任课老师',
  course: '课程',
  campus: '校区',
  building: '楼栋',
  venue: '教室',
  teaching_task: '教学任务',
  holiday: '节假日',
  student: '学生信息',
  schedule_time_profile: '时间模板'
}

/** 从 Content-Disposition 解析文件名（兼容 RFC 5987 的 UTF-8 文件名） */
function fileNameFromHeaders(headers) {
  const cd = headers?.['content-disposition'] || ''
  const star = cd.match(/filename\*=UTF-8''([^;]+)/i)
  if (star) return decodeURIComponent(star[1])
  const plain = cd.match(/filename="?([^";]+)"?/i)
  return plain ? plain[1] : ''
}

export const api = {
  // ---- 认证 ----
  login: (username, password) => http.post('/auth/login', { username, password }),
  changePassword: (data) => http.post('/auth/change-password', data),

  // ---- 通用业务 ----
  list: (path, params) => http.get(`/${path}`, { params }),
  create: (path, data) => http.post(`/${path}`, data),
  update: (path, id, data) => http.put(`/${path}/${id}`, data),
  remove: (path, id) => http.delete(`/${path}/${id}`),
  bulkRemove: (path, ids) => http.delete(`/${path}`, { data: { ids } }),
  options: (path, keyword, limit, filters) => http.get(`/${path}/options`, { params: { keyword, limit, filters } }),

  // ---- Excel 导入 / 导出 ----
  exportEntity: async (path, params) => {
    try {
      const res = await http.get(`/${path}/export`, { params, responseType: 'blob' })
      return { blob: res.data, filename: fileNameFromHeaders(res.headers) || 'export.xlsx' }
    } catch (err) {
      // 导出失败时错误体也是 Blob，需要单独解析出后端提示
      if (err.response?.data instanceof Blob) {
        const text = await err.response.data.text()
        let detail = text
        try {
          detail = JSON.parse(text).detail || text
        } catch {
          detail = text
        }
        throw new Error(detail)
      }
      throw err
    }
  },
  importEntity: (path, file, dryRun, classForm) => {
    const form = new FormData()
    form.append('file', file)
    return http.post(`/${path}/import`, form, {
      params: { dry_run: dryRun || undefined, class_form: classForm || undefined }
    })
  },
  /** 下载导入模板（教学任务按弹窗所选授课形式锁定班型） */
  importTemplate: async (path, classForm) => {
    const res = await http.get(`/${path}/import-template`, {
      params: { class_form: classForm || '' }, responseType: 'blob'
    })
    return {
      blob: res.data,
      filename: fileNameFromHeaders(res.headers) || 'import-template.xlsx'
    }
  },

  // ---- 教学任务导入与确认（中间表）----
  /** 菜单徽标：待确认批次数与行数 */
  importSummary: () => http.get('/import-batches/summary'),
  /** 批次列表（仅管理员），status 可选 pending / committed / discarded；entity 可选 teaching_task / location_import */
  importBatches: (status, entity) => http.get('/import-batches', {
    params: { status: status || undefined, entity: entity || undefined }
  }),
  /** 单个批次详情：batch + rows */
  importBatch: (id) => http.get(`/import-batches/${id}`),
  /** 确认入库：rowIds 为空表示整批确认 */
  commitBatch: (id, rowIds) => http.post(`/import-batches/${id}/commit`, { row_ids: rowIds || [] }),
  /** 排除选中的待确认行（不入库） */
  skipBatchRows: (id, rowIds) => http.post(`/import-batches/${id}/skip`, { row_ids: rowIds }),
  /** 作废整个批次 */
  discardBatch: (id) => http.post(`/import-batches/${id}/discard`),
  /** 删除已作废批次里选中的暂存行（仅中间表） */
  deleteBatchRows: (id, rowIds) => http.post(`/import-batches/${id}/delete-rows`, { row_ids: rowIds }),
  /** 删除已作废的批次及其全部暂存行 */
  deleteBatch: (id) => http.delete(`/import-batches/${id}`),

  // ---- 上课地点导入（同一套中间表批次，entity=location_import）----
  /** 下载「上课地点导入模板」 */
  locationTemplate: async () => {
    const res = await http.get('/import-batches/location-template', { responseType: 'blob' })
    return {
      blob: res.data,
      filename: fileNameFromHeaders(res.headers) || '上课地点导入模板.xlsx'
    }
  },
  /** 上传地点文件：解析 + 严格匹配后进中间表，不直接写排课记录 */
  locationImport: (file) => {
    const form = new FormData()
    form.append('file', file)
    return http.post('/import-batches/location-import', form)
  },

  // ---- 课表网格识别（院系下发的学期课表 → 教学任务）----
  /** 只识别不写库：返回区块、预览行、可选班级 */
  gridPreview: (file) => {
    const form = new FormData()
    form.append('file', file)
    return http.post('/import-batches/grid-preview', form)
  },
  /** 识别结果提交到「导入与确认」中间表；mapping 为 {区块 key: [开课班级名]} */
  gridImport: (file, mapping, semester) => {
    const form = new FormData()
    form.append('file', file)
    form.append('mapping', JSON.stringify(mapping || {}))
    form.append('semester', semester || '')
    return http.post('/import-batches/grid-import', form)
  },

  // ---- 课表留言板（教师提要求/意见，管理员查看并回复）----
  /** 列表：管理员返回全部，教师只返回本人留言 + 管理员回复 */
  boardList: (params) => http.get('/messages', { params }),
  /** 角标用统计：本人留言数、最新回复时间、全站待回复数 */
  boardSummary: () => http.get('/messages/summary'),
  boardCreate: (data) => http.post('/messages', data),
  boardReply: (id, content) => http.post(`/messages/${id}/reply`, { content }),
  boardStatus: (id, status) => http.put(`/messages/${id}`, { status }),
  boardRemove: (id) => http.delete(`/messages/${id}`),

  // ---- 模块字段定义（后端代码内置）----
  schema: (entity) => http.get(`/schemas/${entity}`),

  // ---- 排课单（不绑定学期，学期只体现在教学任务与排课记录上）----
  schedSheets: (params) => http.get('/scheduling/sheets', { params }),
  schedCreateSheet: (data) => http.post('/scheduling/sheets', data),
  schedCopySheet: (id, data) => http.post(`/scheduling/sheets/${id}/copy`, data),
  schedRenameSheet: (id, data) => http.put(`/scheduling/sheets/${id}`, data),
  /** 排课单已选中的教学任务 */
  schedSheetTasks: (id) => http.get(`/scheduling/sheets/${id}/tasks`),
  /** 整份覆盖排课单选中的教学任务 */
  schedSaveSheetTasks: (id, taskIds) => http.put(`/scheduling/sheets/${id}/tasks`, { task_ids: taskIds }),
  schedDeleteSheets: (ids) => http.post('/scheduling/sheets/bulk-delete', { ids }),
  /** 冲突校验：按学期全量扫描（跨排课单），可按班型 / 类型 / 级别 / 处理状态筛选 */
  schedConflicts: (params) => http.get('/scheduling/conflicts', { params }),
  /** 冲突校验的已操作记录（确认 / 忽略留档，含问题快照） */
  schedConflictActions: (params) => http.get('/scheduling/conflicts/actions', { params }),
  /** 确认 / 忽略一条冲突问题；action='revert' 时按问题指纹回退 */
  actConflict: (body) => http.post('/scheduling/conflicts/actions', body),
  /** 按记录 id 回退一条处理记录 */
  deleteConflictAction: (id) => http.delete(`/scheduling/conflicts/actions/${id}`),
  /** 导出排课（教务「排课导入」模板 23 列）：传 sheet_id 导一张，否则按班型+学期合并 */
  schedExport: async (params) => {
    try {
      const res = await http.get('/scheduling/export', { params, responseType: 'blob' })
      return { blob: res.data, filename: fileNameFromHeaders(res.headers) || '排课导出.xlsx' }
    } catch (err) {
      // 导出失败时错误体也是 Blob，需要单独解析出后端提示
      if (err.response?.data instanceof Blob) {
        const text = await err.response.data.text()
        let detail = text
        try {
          detail = JSON.parse(text).detail || text
        } catch {
          detail = text
        }
        throw new Error(detail)
      }
      throw err
    }
  },

  // ---- 排课周次组（排课单级别，预设周次，排课时套用）----
  schedWeekGroups: (sheetId) => http.get(`/scheduling/sheets/${sheetId}/week-groups`),
  schedCreateWeekGroup: (sheetId, data) => http.post(`/scheduling/sheets/${sheetId}/week-groups`, data),
  schedUpdateWeekGroup: (id, data) => http.put(`/scheduling/week-groups/${id}`, data),
  schedDeleteWeekGroup: (id) => http.delete(`/scheduling/week-groups/${id}`),
  // ---- 排课 ----
  schedTimeslots: () => http.get('/scheduling/timeslots'),
  schedSaveTimeslots: (items) => http.put('/scheduling/timeslots', { items }),
  schedResetTimeslots: () => http.post('/scheduling/timeslots/reset'),
  schedSemesters: () => http.get('/scheduling/semesters'),
  /** 学期校历：含学期信息、按月分组的日历与按周视图 */
  schedCalendar: (semester) => http.get('/scheduling/calendar', { params: { semester } }),
  /** 周次维护：顺延区间 + 法定假日候选 + 顺延前后周次对照 */
  schedWeeks: (semester) => http.get('/scheduling/weeks', { params: { semester } }),
  /** 保存周次顺延区间（假期不计教学周次，后续周次顺延） */
  schedSaveWeeks: (semester, skips) => http.put('/scheduling/weeks', { skips }, { params: { semester } }),
  schedImport: (file, dryRun) => {
    const form = new FormData()
    form.append('file', file)
    return http.post(`/scheduling/import${dryRun ? '?dry_run=true' : ''}`, form)
  },
  schedImports: () => http.get('/scheduling/imports'),
  schedOverview: (semester, sheetId) =>
    http.get('/scheduling/overview', { params: { semester, sheet_id: sheetId || null } }),
  /** 排课用教学任务：传 classId 时进度只统计该班级（班级排课页用） */
  schedTasks: (semester, keyword, classId) =>
    http.get('/scheduling/tasks', { params: { semester, keyword, class_id: classId || null } }),
  /** week 传数字时只返回该教学周实际上课的安排；classForm 传授课形式时只返回该形式的班级排课 */
  schedTimetable: (semester, view, refId, sheetId, week, classForm, classId) =>
    http.get('/scheduling/timetable', {
      params: {
        semester, view, ref_id: refId, sheet_id: sheetId || null, week: week || null,
        class_form: classForm || '', class_id: classId || null
      }
    }),
  /** 班级下拉（我的课表按班级筛选，教师账号也可用） */
  schedClasses: () => http.get('/scheduling/classes'),
  /**
   * 本学期全部班级课表，按班级分组一次返回（「我的课表」多班级简版列表）。
   * 教师视角由后端强制：只保留本人有课的班级，他人课程只给时间位置（masked）。
   */
  schedClassTimetables: (semester, classForm) =>
    http.get('/scheduling/timetables', { params: { semester, class_form: classForm || '' } }),
  /** 教师课表：按老师分组的一次取数（管理员专用，批量导出也走它） */
  schedTeacherTimetables: (params) => http.get('/scheduling/teacher-timetables', { params }),
  /** 周次标注：叠加在教师课表上的色块，仅管理员与该教师本人可见 */
  teacherMarkPresets: () => http.get('/scheduling/teacher-marks/presets'),
  listTeacherMarks: (params) => http.get('/scheduling/teacher-marks', { params }),
  createTeacherMark: (data) => http.post('/scheduling/teacher-marks', data),
  updateTeacherMark: (id, data) => http.put(`/scheduling/teacher-marks/${id}`, data),
  deleteTeacherMark: (id) => http.delete(`/scheduling/teacher-marks/${id}`),
  /** 外部课表导入：多文件解析预览（不落库），文件名主干=教师工号 */
  importTeacherMarksPreview: (files) => {
    const form = new FormData()
    for (const f of files) form.append('files', f)
    // 批量上限 200 个文件，解析耗时可能超过默认 120s，单独放宽到 5 分钟
    return http.post('/scheduling/teacher-marks/import-preview', form, { timeout: 300000 })
  },
  /** 外部课表导入：审核确认后批量落「其他」标注 */
  importTeacherMarksConfirm: (items) => http.post('/scheduling/teacher-marks/import-confirm', { items }),
  /** 外部课表导入：审核页编辑后实时复核与系统排课的教师时间冲突 */
  checkTeacherMarkConflicts: (items) => http.post('/scheduling/teacher-marks/check-conflicts', { items }),
  /** 自定义标注标签：管理员可增删，标注记录存最终 label/color，删标签不动已有标注 */
  listTeacherMarkTags: () => http.get('/scheduling/teacher-mark-tags'),
  createTeacherMarkTag: (data) => http.post('/scheduling/teacher-mark-tags', data),
  deleteTeacherMarkTag: (id) => http.delete(`/scheduling/teacher-mark-tags/${id}`),
  schedCreateSlot: (payload) => http.post('/scheduling/slots', payload),
  schedUpdateSlot: (id, payload) => http.put(`/scheduling/slots/${id}`, payload),
  schedDeleteSlot: (id) => http.delete(`/scheduling/slots/${id}`),
  /** 周课表一次性保存：按清单删除 + 新增（不做冲突校验） */
  schedSaveSlotBatch: (data) => http.put('/scheduling/slots/batch', data),
  // 自动排课预览：只算不落库，返回建议 + 失败清单
  schedAutoSchedulePreview: (data) => http.post('/scheduling/auto-schedule/preview', data),
  /** 清空排课：sheetId 有值时只清该排课单（排课单页 / 列表用）；keepLocked=false 连已锁定记录一起删 */
  schedClearSlots: (semester, classId, sheetId, keepLocked = true) =>
    http.delete('/scheduling/slots', {
      params: { semester, keep_locked: keepLocked, class_id: classId || null, sheet_id: sheetId || null }
    }),

  // ---- 任课老师账号（用户即任课老师，原用户管理已并入任课老师页）----
  resetTeacherPassword: (id) => http.post(`/teachers/${id}/reset-password`),

  // ---- 用户与角色管理（学院教务员等管理类账号，仅管理员可用）----
  // axios 拦截器已做 res.data 解包，这里不再重复 .then(r => r.data)
  users: () => http.get('/users'),
  userCreate: (data) => http.post('/users', data),
  userUpdate: (id, data) => http.put(`/users/${id}`, data),
  userResetPassword: (id, password = '') =>
    http.post(`/users/${id}/reset-password`, { password }),
  userDelete: (id) => http.delete(`/users/${id}`),

  // ---- 字典值：班级某字段的 distinct 选项（顶部筛选用）----
  classroomFieldValues: (field) =>
    http.get('/classrooms/field-values', { params: { field } }),
  /** 通用字段 distinct 选项（如 venues 的 room_type 动态下拉） */
  fieldValues: (path, field) =>
    http.get(`/${path}/field-values`, { params: { field } }),
}

export default http

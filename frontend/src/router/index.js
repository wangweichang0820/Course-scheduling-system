import { createRouter, createWebHashHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

// 侧边栏菜单：「我的课表」置顶（登录后默认落地页）；学年学期为一级菜单；
// 班级 / 任课老师 / 课程 / 教室场地归入「基础信息」分组；之后按排课流程：教学任务 → 排课与课表
// 教师角色只保留「教学任务（本人）」「我的课表」与只读的「学年学期与校历」，
// 其余模块（含排课与课表）对其隐藏（teacher: false）
const routes = [
  { path: '/login', name: 'login', component: () => import('@/views/LoginView.vue'), meta: { public: true } },
  {
    path: '/',
    component: () => import('@/layouts/MainLayout.vue'),
    // 登录后落地页按角色决定，交给下方 beforeEach 处理（统一进「我的课表」），
    // 这里不写静态 redirect，否则路由解析阶段就先跳转，守卫里看不到 to.path === '/'
    children: [
      // 我的课表：菜单置顶 + 登录后默认落地页（管理员看全校班级课表，教师只看本人有课的班级）
      { path: 'schedule/mine', name: 'schedule-mine', component: () => import('@/views/MyScheduleView.vue'), meta: { title: '我的课表', icon: 'Calendar' } },
      // 校历对教师开放（只读：不能新增/编辑学期，也不能维护节假日）
      { path: 'semesters', name: 'semesters', component: () => import('@/views/SemesterCalendarView.vue'), meta: { title: '学年学期与校历', icon: 'Calendar', step: 1 } },
      // 节假日校历已合并进「学年学期与校历」页面，旧地址重定向过去（meta 需存在，菜单与守卫会读取）
      { path: 'holidays', redirect: '/semesters', meta: { hidden: true } },
      // 班级：学院教务员可见（需按班级看本院排课），meta.deptOk 开放
      { path: 'classrooms', name: 'classrooms', component: () => import('@/views/ModuleView.vue'), meta: { title: '班级', icon: 'School', entity: 'classroom', step: 2, teacher: false, deptOk: true, group: '基础信息' } },
      { path: 'teachers', name: 'teachers', component: () => import('@/views/TeacherView.vue'), meta: { title: '老师信息', icon: 'Avatar', entity: 'teacher', step: 3, teacher: false } },
      { path: 'students', name: 'students', component: () => import('@/views/ModuleView.vue'), meta: { title: '学生信息', icon: 'User', entity: 'student', step: 3.5, teacher: false } },
      { path: 'courses', name: 'courses', component: () => import('@/views/ModuleView.vue'), meta: { title: '课程', icon: 'Reading', entity: 'course', step: 4, teacher: false, group: '基础信息' } },
      { path: 'venues',
        name: 'venues',
        component: () => import('@/views/VenueView.vue'),
        meta: { title: '教室场地', icon: 'OfficeBuilding', step: 5, teacher: false, group: '基础信息' },
        children: [
          // 旧三级子菜单地址（/venues/campuses 等）统一并回单页
          { path: ':pathMatch(.*)*', redirect: '/venues', meta: { hidden: true } }
        ]
      },
      { path: 'schedule-time-profiles', name: 'schedule-time-profiles', component: () => import('@/views/ModuleView.vue'), meta: { title: '时间模板', icon: 'Timer', entity: 'schedule_time_profile', step: 6, teacher: false, group: '基础信息' } },
      {
        // 教学任务按授课形式拆成三个子菜单；「导入与确认」是其中一页。
        // 父级不挂组件（与「排课与课表」一致），子路由在 MainLayout 的 router-view 直接渲染，
        // 否则三个授课形式子页与「导入与确认」都会被父组件层级吞掉。
        path: 'teaching-tasks',
        redirect: '/teaching-tasks/full-time',
        meta: { title: '教学任务', icon: 'Collection', step: 6, deptOk: true },
        children: [
          { path: 'full-time', name: 'teaching-tasks-full', component: () => import('@/views/ModuleView.vue'), meta: { title: '全日制', entity: 'teaching_task', classForm: '全日制' } },
          { path: 'weekend', name: 'teaching-tasks-weekend', component: () => import('@/views/ModuleView.vue'), meta: { title: '非全日制周末班', entity: 'teaching_task', classForm: '非全日制周末班' } },
          { path: 'intensive', name: 'teaching-tasks-intensive', component: () => import('@/views/ModuleView.vue'), meta: { title: '非全日制集中班', entity: 'teaching_task', classForm: '非全日制集中班' } },
          // 导入与确认：Excel 先进中间表，管理员逐行核对后才写入正式教学任务（仅管理员）
          { path: 'imports', name: 'teaching-tasks-imports', component: () => import('@/views/TaskImportReviewView.vue'), meta: { title: '导入与确认', admin: true, deptOk: false, badge: 'imports' } }
        ]
      },
      {
        // 排课与课表：按班级授课形式拆成三个子菜单（与教学任务一致），
        // 各子菜单只展示 / 新建该授课形式的排课单；排课编辑页仍按排课单进入。
        // 父级只做菜单分组（不挂组件），子路由在 MainLayout 的 router-view 直接渲染，
        // 否则子页面会被父组件的层级吞掉。
        path: 'schedule',
        redirect: '/schedule/full-time',
        meta: { title: '排课与课表', icon: 'Clock', step: 7, teacher: false, deptOk: true },
        children: [
          { path: 'full-time', name: 'schedule-full', component: () => import('@/views/SheetListView.vue'), meta: { title: '全日制', classForm: '全日制' } },
          { path: 'weekend', name: 'schedule-weekend', component: () => import('@/views/SheetListView.vue'), meta: { title: '非全日制周末班', classForm: '非全日制周末班' } },
          { path: 'intensive', name: 'schedule-intensive', component: () => import('@/views/SheetListView.vue'), meta: { title: '非全日制集中班', classForm: '非全日制集中班' } },
          { path: 'conflicts', name: 'schedule-conflicts', component: () => import('@/views/ConflictAuditView.vue'), meta: { title: '冲突校验', teacher: false } },
          // 教师课表：按老师看全学期课表 + 叠「本科课程」等周次标注 + 批量导出简表（zip）
          { path: 'teachers', name: 'schedule-teachers', component: () => import('@/views/TeacherTimetableView.vue'), meta: { title: '教师课表', teacher: false } },
          // 上课地点导入：排课记录的地点字段批量回写，走中间表核对（与教学任务导入分菜单管理）
          { path: 'location-imports', name: 'schedule-location-imports', component: () => import('@/views/TaskImportReviewView.vue'), meta: { title: '上课地点导入', admin: true, teacher: false, deptOk: false, badge: 'location-imports', entity: 'location_import' } }
        ]
      },
      // 用户与角色管理：管理类账号（管理员/学院教务员/只读）的创建、编辑、重置密码
      { path: 'users', name: 'users', component: () => import('@/views/UserView.vue'), meta: { title: '用户与角色', icon: 'UserFilled', admin: true, teacher: false } },
      // 工作量统计：按教师聚合授课学时、核算学时、指导学生
      { path: 'workload/summary', name: 'workload-summary', component: () => import('@/views/WorkloadSummary.vue'), meta: { title: '工作量汇总', icon: 'Histogram', teacher: false, deptOk: true, step: 8 } },
      { path: 'workload/teacher/:id', name: 'workload-teacher', component: () => import('@/views/WorkloadTeacherDetail.vue'), meta: { title: '教师工作量详情', hidden: true, teacher: false, deptOk: true } },
      // 课表留言板：教师提排课要求/意见，管理员查看全部并回复（教师只见本人相关）
      { path: 'board', name: 'board', component: () => import('@/views/MessageBoardView.vue'), meta: { title: '留言板', icon: 'ChatDotSquare', step: 9 } },
      // 以下为排课详情页，不进菜单，教师同样不可访问
      { path: 'schedule/sheets', redirect: '/schedule', meta: { hidden: true } },
      { path: 'schedule/class/:classId', name: 'schedule-class', component: () => import('@/views/SheetListView.vue'), meta: { title: '班级排课', hidden: true, teacher: false, deptOk: true } },
      { path: 'schedule/sheet/:sheetId', name: 'schedule-sheet', component: () => import('@/views/ScheduleView.vue'), meta: { title: '排课编辑', hidden: true, teacher: false, deptOk: true } }
    ]
  }
]

const router = createRouter({
  history: createWebHashHistory(),
  routes
})

router.beforeEach((to) => {
  const store = useAuthStore()
  if (!to.meta.public && !store.isLogin) return { path: '/login', query: { redirect: to.fullPath } }
  if (to.path === '/login' && store.isLogin) return { path: '/' }
  // 登录后统一落地「我的课表」（管理员看全校班级课表，教师只看本人班级）。
  // 必须放在教师分支之前：'/' 这条父路由没有 meta，教师分支会直接 return true，
  // 教师登录后停留在无子路由匹配的 '/' 上，内容区一片空白。
  if (to.path === '/' && store.isLogin) return { path: '/schedule/mine' }
  // 教师角色只看本人的教学任务与我的课表，其余模块不可访问（防止手动输入地址）
  if (store.isTeacher && (to.meta.admin || to.meta.teacher === false)) return { path: '/schedule/mine' }
  // 学院教务员：业务页（meta.deptOk）与公共页可访问；系统维护 / 导入 / 用户管理不可访问
  if (store.isDeptAdmin && (to.meta.admin || to.meta.teacher === false) && to.meta.deptOk !== true) {
    return { path: '/schedule/mine' }
  }
  return true
})

export default router
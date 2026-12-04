import { defineStore } from 'pinia'
import { api } from '@/api'

export const useAuthStore = defineStore('auth', {
  state: () => ({
    token: localStorage.getItem('token') || '',
    user: JSON.parse(localStorage.getItem('user') || 'null')
  }),
  getters: {
    isLogin: (s) => !!s.token,
    isAdmin: (s) => s.user?.role === 'admin',
    isTeacher: (s) => s.user?.role === 'teacher',
    /** 学院教务员（绑定学院的数据范围角色） */
    isDeptAdmin: (s) => s.user?.role === 'dept_admin',
    /** 教务管理人员：管理员或学院教务员（业务页可见性判断用） */
    isStaff: (s) => s.user?.role === 'admin' || s.user?.role === 'dept_admin',
    /** 学院教务员绑定的学院 id（数据范围） */
    departmentId: (s) => s.user?.department_id ?? null,
    /** 教师账号绑定的教师 id，用于课表只读视角 */
    teacherId: (s) => s.user?.teacher_id ?? null,
    /** 初始密码未修改，登录时提醒一次（不强制） */
    needPwdTip: (s) => s.user?.must_change_password === 1
  },
  actions: {
    async login(username, password) {
      const data = await api.login(username, password)
      this.token = data.access_token
      this.user = data.user
      localStorage.setItem('token', this.token)
      localStorage.setItem('user', JSON.stringify(this.user))
    },
    logout() {
      this.token = ''
      this.user = null
      localStorage.removeItem('token')
      localStorage.removeItem('user')
    }
  }
})

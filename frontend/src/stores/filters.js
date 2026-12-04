import { defineStore } from 'pinia'
import { api } from '@/api'

/**
 * 全局业务范围筛选（管理员视角）。
 *
 * 顶部三级下拉：班型(class_form) → 学院(department) → 专业(major)，
 * 筛选值会拼进所有列表请求的 filters 参数，后端 apply_filters 自动生效。
 * 任意值变化时发出 'filters-changed' 事件，页面可以监听重新加载。
 *
 * 设计原则：
 * - 管理员看到全部（筛选为空时不过滤）
 * - 教师/只读账号不需要此筛选（store 可调用但 MainLayout 顶部只对管理员显示）
 * - 当上级筛选改变时，自动清空下级（如切班型 → 清空专业）
 */
export const useFiltersStore = defineStore('filters', {
  state: () => ({
    class_form: '',       // 班型：全日制 / 非全日制周末班 / 非全日制集中班 / '' 全部
    department: '',       // 学院名（与 ClassRoom.department 字段匹配）
    major: '',            // 专业名
    /** 字典选项：按字段缓存 distinct 值，带简单内存缓存 */
    _dictCache: {},       // { fieldName: [values] }
    _cacheAt: {},         // { fieldName: timestamp } 30s 内不重复请求
  }),
  getters: {
    /** 拼给后端列表接口的 filters JSON 对象 */
    asFilters: (s) => {
      const f = {}
      if (s.class_form) f.class_form = s.class_form
      if (s.department) f.department = s.department
      if (s.major) f.major = s.major
      return f
    },
    /** 当前筛选是否有值（决定顶部显示「已筛选」徽标） */
    isActive: (s) => !!(s.class_form || s.department || s.major),
  },
  actions: {
    setClassForm(v) {
      // 上级变时清下级
      if (this.class_form !== v) {
        this.department = ''
        this.major = ''
        this._emit()
      }
      this.class_form = v
    },
    setDepartment(v) {
      if (this.department !== v) {
        this.major = ''
        this._emit()
      }
      this.department = v
    },
    setMajor(v) {
      if (this.major !== v) this._emit()
      this.major = v
    },
    clear() {
      this.class_form = ''
      this.department = ''
      this.major = ''
      this._emit()
    },
    /** 取字典选项：带 30s 内存缓存 */
    async getDict(field) {
      const now = Date.now()
      if (this._cacheAt[field] && now - this._cacheAt[field] < 30_000 && this._dictCache[field]) {
        return this._dictCache[field]
      }
      try {
        const values = await api.classroomFieldValues(field)
        this._dictCache[field] = values || []
        this._cacheAt[field] = now
        return values || []
      } catch {
        return []
      }
    },
    /** 清空字典缓存（班级数据变动时调用） */
    invalidateDict() {
      this._dictCache = {}
      this._cacheAt = {}
    },
    _emit() {
      window.dispatchEvent(new CustomEvent('filters-changed', { detail: this.asFilters }))
    }
  }
})

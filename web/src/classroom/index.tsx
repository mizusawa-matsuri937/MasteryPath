import { AssignmentDetail, Assignments } from './Assignments'
import { Bank } from './Bank'
import { CourseCatalog } from './Catalog'
import { courseHref, type ClassroomCourse } from './common'
import './classroom.css'

export type { ClassroomCourse }
export function Classroom({ course, tab, detailId, onProgress }: {
  course: ClassroomCourse
  tab: 'catalog' | 'bank' | 'assignments'
  detailId?: string
  onProgress: () => void
}) {
  const allowed = tab === 'catalog' || (tab === 'bank'
    ? course.role === 'TEACHER' || course.role === 'ASSISTANT'
    : course.role === 'TEACHER' || course.role === 'STUDENT')
  return (
    <div className="classroom" key={JSON.stringify([course.id, course.role, tab, detailId])}>
      {!allowed ? <p role="alert">当前班级身份无权访问。<a className="link" href={courseHref(course.id, 'catalog')}>返回课程目录</a></p>
        : tab === 'catalog' ? <CourseCatalog course={course} onProgress={onProgress} />
          : tab === 'bank' ? <Bank id={course.id} />
            : detailId ? <AssignmentDetail course={course} detailId={detailId} onProgress={onProgress} />
              : <Assignments course={course} />}
    </div>
  )
}

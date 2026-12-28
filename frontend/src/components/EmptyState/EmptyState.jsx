import { Link } from 'react-router-dom'
import './EmptyState.css'

export default function EmptyState({
  icon: IconComponent,
  title,
  description,
  actionLabel,
  actionTo,
}) {
  return (
    <div className="empty-state">
      {IconComponent && (
        <div className="empty-state-icon">
          <IconComponent size={28} />
        </div>
      )}
      <h3 className="empty-state-title">{title}</h3>
      <p className="empty-state-description">{description}</p>
      {actionLabel && actionTo && (
        <Link to={actionTo} className="btn btn-primary">
          {actionLabel}
        </Link>
      )}
    </div>
  )
}

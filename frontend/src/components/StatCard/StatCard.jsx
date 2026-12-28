import './StatCard.css'

export default function StatCard({
  title,
  value,
  sublabel,
  icon: IconComponent,
  accent = 'cyan',
}) {
  return (
    <div className="card stat-card">
      <div className="stat-card-header">
        <span className="stat-card-title">{title}</span>
        {IconComponent && (
          <span className={`stat-card-icon accent-${accent}`}>
            <IconComponent size={20} />
          </span>
        )}
      </div>
      <div className="stat-card-value">{value}</div>
      {sublabel && <div className="stat-card-sublabel">{sublabel}</div>}
    </div>
  )
}

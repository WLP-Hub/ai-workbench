interface PlaceholderPageProps {
  title: string
  description: string
}

export function PlaceholderPage({ title, description }: PlaceholderPageProps) {
  return (
    <section className="placeholder">
      <h2>{title}</h2>
      <p>{description}</p>
      <p className="muted">骨架占位：具体业务功能将在后续阶段实现。</p>
    </section>
  )
}
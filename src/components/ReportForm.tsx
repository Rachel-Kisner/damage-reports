import { useState, type FormEvent } from 'react'
import { reportsApi } from '../api/reports'
import type { DamageReport, NewDamageReport } from '../types/report'

interface ReportFormProps {
  onCreated: (report: DamageReport) => void
}

export function ReportForm({ onCreated }: ReportFormProps) {
  const [form, setForm] = useState<NewDamageReport>({
    reporterName: '',
    familyEmail: '',
    address: '',
    damageType: '',
    description: '',
  })
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSubmitting(true)
    setError(null)

    try {
      const report = await reportsApi.create(form)
      onCreated(report)
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'An unexpected error occurred while creating the report.',
      )
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <form onSubmit={handleSubmit}>
      <label>
        שם המדווח
        <input
          required
          value={form.reporterName}
          onChange={(event) =>
            setForm({ ...form, reporterName: event.target.value })
          }
        />
      </label>
      <label>
        Family Email
        <input
          type="email"
          autoComplete="email"
          required
          value={form.familyEmail}
          onChange={(event) =>
            setForm({ ...form, familyEmail: event.target.value })
          }
        />
      </label>
      <label>
        כתובת
        <input
          required
          value={form.address}
          onChange={(event) => setForm({ ...form, address: event.target.value })}
        />
      </label>
      <label>
        סוג נזק
        <input
          required
          value={form.damageType}
          onChange={(event) =>
            setForm({ ...form, damageType: event.target.value })
          }
        />
      </label>
      <label>
        תיאור הנזק
        <textarea
          required
          value={form.description}
          onChange={(event) =>
            setForm({ ...form, description: event.target.value })
          }
        />
      </label>
      <button type="submit" disabled={submitting}>
        {submitting ? 'Submitting...' : 'Create report'}
      </button>
      {error && <p role="alert">Error creating report: {error}</p>}
    </form>
  )
}

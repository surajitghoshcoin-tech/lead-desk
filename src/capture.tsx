import { useState } from 'react'
import type { FormEvent } from 'react'
import { Copy } from 'lucide-react'

const inquiryLink = 'https://lead-desk-alpha.vercel.app/?capture=1'
const serviceOptions = [
  'Buy Villa / Apartment (Direct from Owner)',
  'Nurse / Attendant at Home',
  'Medical Equipment (Rent / Purchase)',
  'Doctor Consultation at Home',
  'Web Design',
  'Software Sales',
]
const postTemplates = [
  ['Facebook Property Groups', 'Buying a villa or apartment? Get project pricing and schedule a site visit directly with the owner. Zero brokerage. Send your inquiry here:'],
  ['WhatsApp Status', 'Looking for a villa or apartment, or arranging home care for a family member? Request property details, a home visit, or medical equipment here:'],
  ['NoBroker / 99acres', 'Direct-owner villas and apartments with zero brokerage. Buyers can share their preferred location and budget to request pricing or a site visit:'],
  ['Google Business Profile', 'Need a nurse, attendant or doctor at home, or medical equipment to rent or buy? Share your location and timing so we can confirm availability:'],
  ['Justdial', 'Request at-home nursing, attendant care, doctor visits or equipment rental/purchase. Tell us your city and what you need so our team can follow up:'],
]

export function CaptureShare() {
  const [notice, setNotice] = useState('')

  async function copy(text: string, label: string) {
    try {
      await navigator.clipboard.writeText(text)
      setNotice(label + ' copied.')
    } catch {
      setNotice('Clipboard unavailable. Select and copy the text manually.')
    }
  }

  return <>
    <h2>Capture Free Buyer Leads</h2>
    <label>Public inquiry link<input readOnly value={inquiryLink} onFocus={event => event.target.select()}/></label>
    <button type="button" className="button primary" onClick={() => void copy(inquiryLink, 'Inquiry link')}>
      <Copy size={16}/> Copy link
    </button>
    {notice && <p role="status" className="notice">{notice}</p>}
    {postTemplates.map(([platform, text]) => {
      const post = text + '\n' + inquiryLink
      return <section key={platform} className="detail-section">
        <h3>{platform}</h3>
        <p className="capture-post">{post}</p>
        <button type="button" className="button" onClick={() => void copy(post, platform + ' template')}>
          <Copy size={16}/> Copy {platform} template
        </button>
      </section>
    })}
  </>
}

export function PublicCapture({ submit }: { submit: (body: string) => Promise<unknown> }) {
  const [busy, setBusy] = useState(false)
  const [received, setReceived] = useState(false)
  const [error, setError] = useState('')

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const form = new FormData(event.currentTarget)
      await submit(JSON.stringify(Object.fromEntries(form)))
      setReceived(true)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'We couldn’t submit your inquiry. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  return <main className="capture-page">
    <section className="capture-card dialog-inner" aria-labelledby="capture-title">
      <h1 id="capture-title">Request Property Details or Home Care Service</h1>
      {received ? <p role="status" className="notice">Thank you. We received your inquiry and will follow up using the contact details you provided.</p>
        : <form onSubmit={send}>
          <label>Full name<input name="name" autoComplete="name" maxLength={120} required/></label>
          <label>Phone / WhatsApp number<input name="phone" type="tel" autoComplete="tel" maxLength={50} required/></label>
          <label>Email address (optional)<input name="email" type="email" autoComplete="email" maxLength={254}/></label>
          <label>Service needed<select name="service" defaultValue="" required>
            <option value="" disabled>Choose a service</option>
            {serviceOptions.map(service => <option key={service}>{service}</option>)}
          </select></label>
          <label>City / location<input name="city" autoComplete="address-level2" maxLength={80} required/></label>
          <label>Requirement details<textarea name="notes" rows={4} maxLength={1500} required
            aria-describedby="inquiry-hint"/></label>
          <p id="inquiry-hint" className="hint">Include your preferred timing. Leave out medical records and identity documents.</p>
          {error && <p role="alert" className="notice">{error}</p>}
          <button type="submit" className="button primary" disabled={busy}>
            {busy ? 'Submitting…' : 'Submit inquiry'}
          </button>
        </form>}
    </section>
  </main>
}

import { Building2, HeartPulse, House, Monitor, Workflow } from 'lucide-react'

export const verticals = {
  real_estate: { title: 'Real estate', icon: Building2, color: 'violet' },
  healthcare: { title: 'Healthcare', icon: HeartPulse, color: 'rose' },
  homecare: { title: 'Homecare', icon: House, color: 'amber' },
  web_design: { title: 'Web design', icon: Monitor, color: 'blue' },
  software_sales: { title: 'Software sales', icon: Workflow, color: 'green' },
}

export type Vertical = keyof typeof verticals
export type Status = 'new' | 'qualified' | 'contacted' | 'closed'
export const statuses: Status[] = ['new', 'qualified', 'contacted', 'closed']

export interface Check {
  status: number | null
  latency_ms: number | null
  viewport: boolean | null
  final_url: string | null
  error?: string
}

export interface Lead {
  id: number
  vertical: Vertical
  name: string
  company?: string
  source_url?: string
  address?: string
  website?: string
  website_listed?: boolean
  city?: string
  locality?: string
  budget?: string
  property_type?: string
  timeline_days?: number | null
  phone: string | null
  email: string | null
  created_at: string
  score: number
  hot: boolean
  urgent: boolean
  status: Status
  provider: string
  email_state: string
  subject: string
  message: string
  pain_points: string[]
  audit: { missing: boolean; findings: string[]; https?: Check; http?: Check } | null
  whatsapp_url: string | null
  deduplicated?: boolean
}

export const samples: Record<Vertical, object> = {
  real_estate: { name: 'Aarav Rao', phone: '9876543210', city: 'Bengaluru',
    locality: 'Whitefield', budget: '₹95 lakh', property_type: '2 BHK', timeline_days: 60 },
  healthcare: { name: 'Meera Shah', phone: '9876543211', city: 'Pune', service: 'Doctor consultation at home' },
  homecare: { name: 'Diya Patel', phone: '9876543212', city: 'Ahmedabad',
    service: 'Hospital bed rental and nursing at home', urgency: 'urgent' },
  web_design: { name: 'Samira Sen', email: 'samira@example.com', company: 'Studio North',
    website: 'https://example.com' },
  software_sales: { name: 'Kabir Das', email: 'kabir@example.com', company: 'Cedar Logistics',
    notes: 'Manual data entry, reporting delays and a scaling backlog.' },
}


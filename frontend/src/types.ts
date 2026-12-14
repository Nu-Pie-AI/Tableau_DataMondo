// API shapes (docs/spec.md section 4). Keep in step with the backend's answers.

export type Me = {
  person: { user_id: string; display_name: string | null }
  access: { is_admin: boolean }
}

export type Note = {
  id: number
  author: { user_id: string; display_name: string }
  text: string
  title: string
  tags: string[]
  ai_checked: boolean
  created_at: string
  can_delete: boolean
}

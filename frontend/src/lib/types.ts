export type FieldType = "text" | "textarea" | "select" | "checkboxes" | "date";

export interface FormFieldSchema {
  id: string;
  label: string;
  type: FieldType;
  required: boolean;
  placeholder: string;
  options: string[];
}

export interface CategorySchema {
  id: string;
  name: string;
  description: string;
  fields: FormFieldSchema[];
}

export interface Milestone {
  milestone_id: number;
  title: string;
  description: string;
  state: "open" | "closed";
  due_on: string | null;
  updated_at: string;
}

export interface Attachment {
  attachment_id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  download_url?: string;
}

export interface RequestSummary {
  request_id: string;
  title: string;
  category_id: string;
  category_name: string;
  status: string;
  status_label: string;
  github_state?: "open" | "closed";
  is_closed?: boolean;
  close_reason?: "completed" | "not_planned" | null;
  milestone_id: number | null;
  milestone_title: string | null;
  milestone_due_on: string | null;
  created_by_name: string;
  comment_count: number;
  attachment_count: number;
  created_at: string;
  updated_at: string;
}

export interface CommentItem {
  comment_id: string;
  request_id: string;
  author_type: "customer" | "developer";
  author_name: string;
  body: string;
  attachments: Attachment[];
  created_at: string;
  updated_at: string;
}

export interface RequestDetail extends RequestSummary {
  form_answers: Record<string, unknown>;
  customer_markdown: string;
  attachments: Attachment[];
  comments: CommentItem[];
}

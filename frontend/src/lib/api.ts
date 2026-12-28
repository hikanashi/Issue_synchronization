import { clearSession, getValidIdToken } from "./auth";
import type {
  Attachment,
  CategorySchema,
  CommentItem,
  Milestone,
  RequestDetail,
  RequestSummary,
} from "./types";

const API_BASE_URL = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").replace(
  /\/$/,
  ""
);

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const token = await getValidIdToken();
  const headers: Record<string, string> = {
    ...(init?.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  if (init?.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  const resp = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
  });

  if (resp.status === 401) {
    clearSession();
  }

  if (!resp.ok) {
    let detail = `APIエラー (${resp.status})`;
    try {
      const errJson = await resp.json();
      if (errJson.detail) detail = String(errJson.detail);
    } catch {
      // fallback
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export async function fetchCategories(): Promise<CategorySchema[]> {
  const data = await apiFetch<{ categories: CategorySchema[] }>("/api/categories");
  return data.categories;
}

export async function fetchMilestones(signal?: AbortSignal): Promise<Milestone[]> {
  const data = await apiFetch<{ milestones: Milestone[] }>("/api/milestones", {
    signal,
  });
  return data.milestones;
}

export async function fetchRequests(
  params?: {
    category_id?: string;
    milestone?: string;
    status?: string;
    q?: string;
  },
  signal?: AbortSignal
): Promise<RequestSummary[]> {
  const search = new URLSearchParams();
  if (params?.category_id) search.set("category_id", params.category_id);
  if (params?.milestone) search.set("milestone", params.milestone);
  if (params?.status) search.set("status", params.status);
  if (params?.q) search.set("q", params.q);
  const qs = search.toString();
  const data = await apiFetch<{ requests: RequestSummary[] }>(
    `/api/requests${qs ? `?${qs}` : ""}`,
    { signal }
  );
  return data.requests;
}

export async function fetchRequestDetail(requestId: string): Promise<RequestDetail> {
  return apiFetch<RequestDetail>(`/api/requests/${encodeURIComponent(requestId)}`);
}

export async function createRequest(payload: {
  title: string;
  category_id: string;
  answers: Record<string, unknown>;
  attachments: Attachment[];
}): Promise<RequestDetail> {
  return apiFetch<RequestDetail>("/api/requests", {
    method: "POST",
    body: JSON.stringify({
      title: payload.title,
      category_id: payload.category_id,
      answers: payload.answers,
      attachment_ids: payload.attachments.map((a) => a.attachment_id),
    }),
  });
}

export async function postComment(
  requestId: string,
  payload: { body: string; attachments: Attachment[] }
): Promise<CommentItem> {
  return apiFetch<CommentItem>(
    `/api/requests/${encodeURIComponent(requestId)}/comments`,
    {
      method: "POST",
      body: JSON.stringify({
        body: payload.body,
        attachment_ids: payload.attachments.map((a) => a.attachment_id),
      }),
    }
  );
}

export async function uploadAttachmentFile(file: File): Promise<Attachment> {
  const presigned = await apiFetch<{
    upload_url: string;
    expires_in: number;
    attachment: Attachment;
  }>("/api/attachments/presign", {
    method: "POST",
    body: JSON.stringify({
      filename: file.name,
      content_type: file.type || "application/octet-stream",
      size_bytes: file.size,
    }),
  });

  const putResp = await fetch(presigned.upload_url, {
    method: "PUT",
    headers: {
      "Content-Type": file.type || "application/octet-stream",
    },
    body: file,
  });

  if (!putResp.ok) {
    throw new Error(`ファイルのアップロードに失敗しました (${putResp.status})`);
  }
  return presigned.attachment;
}

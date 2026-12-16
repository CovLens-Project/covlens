// Browser -> S3 direct PUT (CLAUDE.md security: the file never goes through the API).
// XMLHttpRequest because fetch has no upload progress.
export function putFile(
  url: string,
  headers: Record<string, string>,
  file: File,
  onProgress: (percent: number) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    for (const [name, value] of Object.entries(headers)) xhr.setRequestHeader(name, value);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100));
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve();
      else reject(new Error(`S3 PUT failed: HTTP ${xhr.status}`));
    };
    xhr.onerror = () => reject(new Error("S3 PUT failed: network error"));
    xhr.send(file);
  });
}

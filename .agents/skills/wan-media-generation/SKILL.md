---
name: wan-media-generation
description: Generate authorized D&T images with wan2.7-image-pro and videos with wan3.0-video using the repository CLI. Use for dispatched Wan text-to-image or text-to-video tasks.
---

# Wan media generation

Run from the D&T checkout containing `scripts/generate_wan_media.py`. These
commands make paid calls. Run them only for an authorized dispatch after any
project hold is lifted. Keep media and receipts under `C:\assets\D&T`.

## Inputs

- Use the Alibaba Cloud Model Studio workspace ID and its region
  (`cn-beijing` or `ap-southeast-1`). The examples use `cn-beijing`.
- Use a UTF-8 prompt text file and a new absolute output path below
  `C:\assets\D&T`. Both the output and its receipt path must be new.
- Use `DASHSCOPE_API_KEY` from the process environment, or append
  `--key-file "<private app-delivered key file>"` to use that file exclusively.
  Keep the file private. Never include the key value in chat, commands,
  prompts, the repository, logs or receipts.

## Image Assistant

Generate one 1K PNG with `wan2.7-image-pro`.

```powershell
Set-Location 'C:\Users\Administrator\Documents\D&T'
& 'C:\Users\Administrator\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' scripts\generate_wan_media.py image --region cn-beijing --workspace-id '<workspace-id>' --prompt-file '<absolute UTF-8 prompt file>' --output 'C:\assets\D&T\<new-name>.png'
```

## Video Assistant

Generate a 5-second 480P 9:16 MP4 with `wan3.0-video`.

```powershell
Set-Location 'C:\Users\Administrator\Documents\D&T'
& 'C:\Users\Administrator\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' scripts\generate_wan_media.py video --region cn-beijing --workspace-id '<workspace-id>' --prompt-file '<absolute UTF-8 prompt file>' --output 'C:\assets\D&T\<new-name>.mp4'
```

Allow up to 15 minutes for submission and polling, plus up to two minutes for
download. Let the command exit before reading its output files.

## Results

- Exit `0` writes the media and adjacent `<stem>.receipt.json`. The receipt
  stores `model`, `request_id` (creation request), `task_id` (`null` for
  image), UTC `timestamp`, `prompt`, `output_file` and `output_sha256`.
  Check the hash with `(Get-FileHash -Algorithm SHA256 '<output file>').Hash.ToLower()`.
  Report the media and receipt paths and available request/task IDs to the
  dispatching lead.
- Exit `2` reports invalid inputs or an occupied destination. Exit `1`
  reports a generation, timeout or I/O failure. The diagnostic includes safe
  provider status, code and IDs when available. Return the exact diagnostic
  to the dispatching lead. Stop after any failed or ambiguous paid submission.
  Do not submit a second creation request or substitute a model.

## Provider references

- [Wan2.7 Image Generation API](https://www.alibabacloud.com/help/en/model-studio/wan-image-generation-and-editing-api-reference)
- [Wan3.0 Video Generation API](https://www.alibabacloud.com/help/en/model-studio/wan3-video-generation-api-reference/)

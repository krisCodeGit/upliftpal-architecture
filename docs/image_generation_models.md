Image Generation with OpenAI or KieAI image models


Json/payload we pass to KeyAI -
=========================
{
  "prompt": "Body recomposition forecast after 12 weeks focused on recomp goals at a intermediate training level. Studio lighting, toned muscles, confident posture, photoreal portrait framing.",
  "enableTranslation": true,
  "aspectRatio": "3:4",
  "outputFormat": "png",
  "promptUpsampling": false,
  "model": "<KEYAI_IMAGE_EDIT_MODEL env>",
  "inputImage": "https://.../upliftpal/vision/upliftpal-1731871380.png"  // only when a reference photo is uploaded
}
That JSON is POSTed to https://api.kie.ai/api/v1/flux/kontext/generate with the Authorization: Bearer <KEYAI_API_KEY> header set by _keyai_headers()

OpenAI image, json we pass to OpenAI -
=====================================

{
  "model": "<OPENAI_IMAGE_EDIT_MODEL env>",
  "prompt": "<the same physique prompt we send to KeyAI>",
  "size": "<IMAGE_EDIT_SIZE env (default 512x512)>"
}
We build JSON params (model, prompt, size) inside _generate_image. If a reference photo is uploaded by user, we call client.images.edit(params, image_buffer). The image_buffer is the uploaded photo resized to the server’s max dimension and sent as a multipart upload, so the JSON fields remain the same (model, prompt, size), but OpenAI receives it as an edit request with the binary file payload. 

Set IMAGE_EDIT_PROVIDER to “openai”, “keyai”, or leave it blank to auto-pick (prefers KeyAI when configured, otherwise OpenAI). If neither provider is configured, we skip image generation and only return the textual preview.

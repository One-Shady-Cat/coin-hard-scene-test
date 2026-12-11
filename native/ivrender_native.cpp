// Standalone Coin renderer for the hard-scene .iv files, linked directly against a Coin build
// (no FreeCAD, no pivy). Hidden Win32 window + WGL context, offscreen framebuffer object,
// SoRenderManager with an explicit pipeline. Writes <out>/<scene>-<pipeline>.ppm and prints one
// JSON line per render with the manager's RenderResult (requested/used pipeline, fallback reason).
//
//   ivrender_native.exe <out dir> <file.iv> [<file.iv> ...]
#include <windows.h>
#include <GL/gl.h>
#include <Inventor/SoDB.h>
#include <Inventor/SoInput.h>
#include <Inventor/SoRenderManager.h>
#include <Inventor/SbViewportRegion.h>
#include <Inventor/SbColor4f.h>
#include <Inventor/nodekits/SoNodeKit.h>
#include <Inventor/nodes/SoSeparator.h>
#include <cstdio>
#include <string>
#include <vector>

typedef void (APIENTRY *PFNGLGENFRAMEBUFFERS)(GLsizei, GLuint *);
typedef void (APIENTRY *PFNGLBINDFRAMEBUFFER)(GLenum, GLuint);
typedef void (APIENTRY *PFNGLGENRENDERBUFFERS)(GLsizei, GLuint *);
typedef void (APIENTRY *PFNGLBINDRENDERBUFFER)(GLenum, GLuint);
typedef void (APIENTRY *PFNGLRENDERBUFFERSTORAGE)(GLenum, GLenum, GLsizei, GLsizei);
typedef void (APIENTRY *PFNGLFRAMEBUFFERRENDERBUFFER)(GLenum, GLenum, GLenum, GLuint);
typedef GLenum (APIENTRY *PFNGLCHECKFRAMEBUFFERSTATUS)(GLenum);
#define GL_FRAMEBUFFER 0x8D40
#define GL_RENDERBUFFER 0x8D41
#define GL_RGBA8 0x8058
#define GL_DEPTH24_STENCIL8 0x88F0
#define GL_COLOR_ATTACHMENT0 0x8CE0
#define GL_DEPTH_STENCIL_ATTACHMENT 0x821A
#define GL_FRAMEBUFFER_COMPLETE 0x8CD5

static const int W = 1100, H = 600;

static const char * pipeName(SoRenderManager::RenderPipeline p)
{ return p == SoRenderManager::RenderPipeline::DRAW_LIST ? "DrawList" : "LegacyGL"; }

static const char * fallbackName(SoRenderManager::RenderResult::FallbackReason r)
{
  switch (r) {
  case SoRenderManager::RenderResult::FallbackReason::NONE: return "NONE";
  case SoRenderManager::RenderResult::FallbackReason::MANAGER_FEATURE_UNSUPPORTED: return "MANAGER_FEATURE_UNSUPPORTED";
  case SoRenderManager::RenderResult::FallbackReason::CONTEXT_UNSUPPORTED: return "CONTEXT_UNSUPPORTED";
  case SoRenderManager::RenderResult::FallbackReason::BACKEND_INITIALIZATION_FAILED: return "BACKEND_INITIALIZATION_FAILED";
  case SoRenderManager::RenderResult::FallbackReason::TRAVERSAL_UNSUPPORTED: return "TRAVERSAL_UNSUPPORTED";
  }
  return "?";
}

int main(int argc, char ** argv)
{
  if (argc < 3) { std::fprintf(stderr, "usage: ivrender_native <outdir> <file.iv>...\n"); return 2; }
  std::string outdir = argv[1];

  WNDCLASSA wc = {}; wc.lpfnWndProc = DefWindowProcA; wc.hInstance = GetModuleHandleA(nullptr); wc.lpszClassName = "ivrender";
  RegisterClassA(&wc);
  HWND hwnd = CreateWindowA("ivrender", "ivrender", WS_OVERLAPPEDWINDOW, 0, 0, 64, 64, nullptr, nullptr, wc.hInstance, nullptr);
  HDC hdc = GetDC(hwnd);
  PIXELFORMATDESCRIPTOR pfd = { sizeof(pfd), 1, PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER, PFD_TYPE_RGBA,
                                32, 0,0,0,0,0,0, 8, 0, 0,0,0,0,0, 24, 8, 0, PFD_MAIN_PLANE, 0, 0,0,0 };
  SetPixelFormat(hdc, ChoosePixelFormat(hdc, &pfd), &pfd);
  HGLRC rc = wglCreateContext(hdc);
  if (!rc || !wglMakeCurrent(hdc, rc)) { std::fprintf(stderr, "no GL context\n"); return 3; }
  std::printf("{\"gl_version\": \"%s\", \"renderer\": \"%s\"}\n", (const char *)glGetString(GL_VERSION), (const char *)glGetString(GL_RENDERER));

  auto genFB = (PFNGLGENFRAMEBUFFERS)wglGetProcAddress("glGenFramebuffers");
  auto bindFB = (PFNGLBINDFRAMEBUFFER)wglGetProcAddress("glBindFramebuffer");
  auto genRB = (PFNGLGENRENDERBUFFERS)wglGetProcAddress("glGenRenderbuffers");
  auto bindRB = (PFNGLBINDRENDERBUFFER)wglGetProcAddress("glBindRenderbuffer");
  auto storRB = (PFNGLRENDERBUFFERSTORAGE)wglGetProcAddress("glRenderbufferStorage");
  auto attRB = (PFNGLFRAMEBUFFERRENDERBUFFER)wglGetProcAddress("glFramebufferRenderbuffer");
  auto check = (PFNGLCHECKFRAMEBUFFERSTATUS)wglGetProcAddress("glCheckFramebufferStatus");
  GLuint fbo = 0, color = 0, depth = 0;
  genFB(1, &fbo); bindFB(GL_FRAMEBUFFER, fbo);
  genRB(1, &color); bindRB(GL_RENDERBUFFER, color); storRB(GL_RENDERBUFFER, GL_RGBA8, W, H);
  attRB(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, color);
  genRB(1, &depth); bindRB(GL_RENDERBUFFER, depth); storRB(GL_RENDERBUFFER, GL_DEPTH24_STENCIL8, W, H);
  attRB(GL_FRAMEBUFFER, GL_DEPTH_STENCIL_ATTACHMENT, GL_RENDERBUFFER, depth);
  if (check(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) { std::fprintf(stderr, "FBO incomplete\n"); return 4; }

  SoDB::init(); SoNodeKit::init();
  const SoRenderManager::RenderPipeline pipes[2] = { SoRenderManager::RenderPipeline::LEGACY_GL, SoRenderManager::RenderPipeline::DRAW_LIST };
  std::vector<unsigned char> px(W * H * 3), row(W * 3);
  for (int a = 2; a < argc; ++a) {
    std::string path = argv[a];
    std::string stem = path.substr(path.find_last_of("/\\") + 1); stem = stem.substr(0, stem.rfind('.'));
    for (auto pipe : pipes) {
      SoInput in;
      if (!in.openFile(path.c_str())) { std::printf("{\"scene\": \"%s\", \"error\": \"open\"}\n", stem.c_str()); continue; }
      SoSeparator * root = SoDB::readAll(&in);
      if (!root) { std::printf("{\"scene\": \"%s\", \"error\": \"parse\"}\n", stem.c_str()); continue; }
      root->ref();
      bindFB(GL_FRAMEBUFFER, fbo);
      {
        SoRenderManager rm;
        rm.setSceneGraph(root);
        rm.setWindowSize(SbVec2s(W, H)); rm.setSize(SbVec2s(W, H));
        rm.setViewportRegion(SbViewportRegion(W, H));
        rm.setBackgroundColor(SbColor4f(0.35f, 0.35f, 0.55f, 1.0f));
        rm.setRenderPipeline(pipe);
        for (int i = 0; i < 3; ++i) rm.render(TRUE, TRUE);
        glFinish();
        const SoRenderManager::RenderResult & r = rm.getLastRenderResult();
        glPixelStorei(GL_PACK_ALIGNMENT, 1);
        glReadPixels(0, 0, W, H, GL_RGB, GL_UNSIGNED_BYTE, px.data());
        for (int y = 0; y < H / 2; ++y) {   // flip to top-down rows
          std::memcpy(row.data(), &px[y * W * 3], W * 3);
          std::memcpy(&px[y * W * 3], &px[(H - 1 - y) * W * 3], W * 3);
          std::memcpy(&px[(H - 1 - y) * W * 3], row.data(), W * 3);
        }
        std::string out = outdir + "/" + stem + "-" + pipeName(pipe) + ".ppm";
        FILE * f = std::fopen(out.c_str(), "wb");
        std::fprintf(f, "P6\n%d %d\n255\n", W, H); std::fwrite(px.data(), 1, px.size(), f); std::fclose(f);
        std::printf("{\"scene\": \"%s\", \"pipeline\": \"%s\", \"requested\": \"%s\", \"used\": \"%s\", \"fallback\": \"%s\", \"rendered\": %d, \"ppm\": \"%s\"}\n",
                    stem.c_str(), pipeName(pipe), pipeName(r.requestedPipeline), pipeName(r.usedPipeline), fallbackName(r.fallbackReason),
                    (int)r.rendered, out.c_str());
        std::fflush(stdout);
      }
      root->unref();
    }
  }
  wglMakeCurrent(nullptr, nullptr); wglDeleteContext(rc); ReleaseDC(hwnd, hdc); DestroyWindow(hwnd);
  return 0;
}

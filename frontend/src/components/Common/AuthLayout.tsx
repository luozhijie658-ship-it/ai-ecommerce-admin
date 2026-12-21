import { Appearance } from "@/components/Common/Appearance"
import { Logo } from "@/components/Common/Logo"

export function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <main className="auth-layout relative grid min-h-svh place-items-center px-4 py-20">
      <div className="absolute top-5 right-5">
        <Appearance />
      </div>
      <div className="grid w-full max-w-md overflow-hidden rounded-3xl border bg-card shadow-2xl shadow-slate-900/10 md:max-w-4xl md:grid-cols-[0.9fr_1.1fr] dark:shadow-slate-950/40">
        <div className="relative hidden min-h-[34rem] bg-slate-800 md:block">
          <img
            src="/images/login.webp"
            alt=""
            className="absolute inset-0 size-full object-cover"
          />
        </div>
        <div className="flex flex-col justify-center p-6 sm:p-10 lg:p-14 [&_input]:h-11 [&_h1]:text-2xl [&_a]:text-primary">
          <Logo asLink={false} className="mb-10 text-lg [&_img]:size-9" />
          {children}
        </div>
      </div>
    </main>
  )
}

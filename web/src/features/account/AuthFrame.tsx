import type { ReactNode } from "react";

/** The centred page around the sign-in, sign-up and new password forms. */
export function AuthFrame({ children, intro = "Sort the wheat from the chaff." }: { children: ReactNode; intro?: string }) {
  return (
    <main className="grid min-h-screen place-items-center px-4 py-8">
      <div className="animate-rise w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center text-center">
          <svg aria-hidden viewBox="0 0 24 24" className="mb-3 size-10">
            <path d="M12 2.5c3.6 3.2 5.4 6.4 5.4 9.6a5.4 5.4 0 0 1-10.8 0c0-3.2 1.8-6.4 5.4-9.6Z" className="fill-accent" />
            <path d="M12 7v13.5" className="stroke-bg" strokeWidth="1.4" strokeLinecap="round" />
            <path d="M12 11.5 9.4 9.6M12 14.8l-3-2.2M12 11.5l2.6-1.9M12 14.8l3-2.2" className="stroke-bg" strokeWidth="1.2" strokeLinecap="round" fill="none" />
          </svg>
          <h1 className="font-serif text-3xl font-semibold tracking-tight">Winnowbox</h1>
          <p className="mt-1 text-sm text-muted">{intro}</p>
        </div>
        {children}
      </div>
    </main>
  );
}

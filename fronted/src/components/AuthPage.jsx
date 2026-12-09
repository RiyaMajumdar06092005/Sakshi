"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

export default function AuthPage({ initialMode = "login", onAuthSuccess = null }) {
  const router = useRouter();
  const [mode, setMode] = useState(initialMode); // "login" | "register"
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [existingUser, setExistingUser] = useState(null);

  useEffect(() => {
    setMode(initialMode);
  }, [initialMode]);

  useEffect(() => {
    const token = localStorage.getItem("sakshi_token");
    if (!token) return;
    fetch("/api/auth/me", {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data?.user) setExistingUser(data.user);
      })
      .catch(() => {});
  }, []);

  function switchMode(nextMode) {
    setMode(nextMode);
    setError("");
  }

  function handleLogoutExisting() {
    localStorage.removeItem("sakshi_token");
    localStorage.removeItem("sakshi_user");
    setExistingUser(null);
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");

    const cleanEmail = email.trim();
    if (mode === "register") {
      if (name.trim().length < 2) {
        setError("Please enter your full name (at least 2 characters).");
        return;
      }
      if (password.length < 6) {
        setError("Password must be at least 6 characters.");
        return;
      }
      if (password !== confirmPassword) {
        setError("Passwords do not match.");
        return;
      }
    }

    setSubmitting(true);
    try {
      const endpoint =
        mode === "register" ? "/api/auth/register" : "/api/auth/login";
      const payload =
        mode === "register"
          ? { name: name.trim(), email: cleanEmail, password }
          : { email: cleanEmail, password };

      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();

      if (!res.ok) {
        setError(data.error || "Authentication failed. Please try again.");
        setSubmitting(false);
        return;
      }

      localStorage.setItem("sakshi_token", data.token);
      localStorage.setItem("sakshi_user", JSON.stringify(data.user));
      if (onAuthSuccess) {
        onAuthSuccess(data.user);
      } else {
        router.replace("/");
      }
    } catch {
      setError("Could not connect to the server. Please try again.");
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-shell" role="main">
      <div className="auth-card card">
        <div className="auth-header">
          <img
            src="/sakshi-logo.jpg"
            alt="SAKSHI logo"
            className="brand-logo"
            width={72}
            height={72}
          />
          <h1>SAKSHI</h1>
          <p className="auth-subtitle">
            {mode === "login"
              ? "Welcome back. Sign in to continue."
              : "Create your SAKSHI account."}
          </p>
        </div>

        {existingUser && (
          <div className="auth-session-banner">
            <span>
              Signed in as <strong>{existingUser.name}</strong>
            </span>
            <div className="auth-session-actions">
              <button
                type="button"
                className="link-btn"
                onClick={() =>
                  onAuthSuccess ? onAuthSuccess(existingUser) : router.push("/")
                }
              >
                Open SAKSHI
              </button>
              <button
                type="button"
                className="link-btn"
                onClick={handleLogoutExisting}
              >
                Logout
              </button>
            </div>
          </div>
        )}

        <div className="auth-tabs" role="tablist" aria-label="Authentication mode">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "login"}
            className={`auth-tab ${mode === "login" ? "is-active" : ""}`}
            onClick={() => switchMode("login")}
          >
            Login
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "register"}
            className={`auth-tab ${mode === "register" ? "is-active" : ""}`}
            onClick={() => switchMode("register")}
          >
            Register
          </button>
        </div>

        {error && (
          <div className="auth-error" role="alert">
            {error}
          </div>
        )}

        <form className="auth-form" onSubmit={handleSubmit} noValidate>
          {mode === "register" && (
            <div className="field">
              <label htmlFor="auth-name">Full Name</label>
              <input
                id="auth-name"
                type="text"
                autoComplete="name"
                placeholder="Enter your name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
              />
            </div>
          )}

          <div className="field">
            <label htmlFor="auth-email">Email</label>
            <input
              id="auth-email"
              type="email"
              autoComplete="email"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>

          <div className="field">
            <label htmlFor="auth-password">Password</label>
            <div className="password-wrap">
              <input
                id="auth-password"
                type={showPassword ? "text" : "password"}
                autoComplete={
                  mode === "register" ? "new-password" : "current-password"
                }
                placeholder={
                  mode === "register" ? "At least 6 characters" : "Enter password"
                }
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
              <button
                type="button"
                className="toggle-pw-btn"
                onClick={() => setShowPassword((prev) => !prev)}
                aria-label={showPassword ? "Hide password" : "Show password"}
              >
                {showPassword ? "Hide" : "Show"}
              </button>
            </div>
          </div>

          {mode === "register" && (
            <div className="field">
              <label htmlFor="auth-confirm-password">Confirm Password</label>
              <input
                id="auth-confirm-password"
                type={showPassword ? "text" : "password"}
                autoComplete="new-password"
                placeholder="Re-enter password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                required
              />
            </div>
          )}

          <button
            type="submit"
            className="btn btn-primary btn-xl auth-submit"
            disabled={submitting}
          >
            {submitting
              ? mode === "register"
                ? "Creating Account…"
                : "Signing In…"
              : mode === "register"
              ? "Create Account"
              : "Login"}
          </button>
        </form>

        <p className="auth-switch-note">
          {mode === "login" ? (
            <>
              New to SAKSHI?{" "}
              <button
                type="button"
                className="link-btn"
                onClick={() => switchMode("register")}
              >
                Register here
              </button>
            </>
          ) : (
            <>
              Already have an account?{" "}
              <button
                type="button"
                className="link-btn"
                onClick={() => switchMode("login")}
              >
                Login here
              </button>
            </>
          )}
        </p>
      </div>
    </main>
  );
}

import AuthPage from "../../components/AuthPage";

export const metadata = {
  title: "SAKSHI — Login",
};

export default function LoginRoute() {
  return <AuthPage initialMode="login" />;
}

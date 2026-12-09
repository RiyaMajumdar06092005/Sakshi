import AuthPage from "../../components/AuthPage";

export const metadata = {
  title: "SAKSHI — Register",
};

export default function RegisterRoute() {
  return <AuthPage initialMode="register" />;
}

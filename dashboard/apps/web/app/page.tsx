import { redirect } from "next/navigation";

/** `/` hosted the retired Builder (ADR 0239), so the landing route is the Sandboxes page. */
export default function Home() {
  redirect("/sandboxes");
}

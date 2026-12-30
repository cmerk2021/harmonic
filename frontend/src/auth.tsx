import { createContext, useContext } from "react";

export interface Me {
  username: string;
  is_admin: boolean;
}
export const AuthCtx = createContext<{ me: Me | null; logout: () => void }>({ me: null, logout: () => {} });
export const useAuth = () => useContext(AuthCtx);

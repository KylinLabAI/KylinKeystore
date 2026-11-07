export declare class Secret {
  constructor(value: string);
  expose(): string;
  toString(): string;
}

export declare class KylinKeystore {
  static set(name: string, value: string): void;
  static get(name: string): Secret | null;
  static delete(name: string): void;
  static exists(name: string): boolean;
  static backendName(): string;
  static lastError(): string;
}

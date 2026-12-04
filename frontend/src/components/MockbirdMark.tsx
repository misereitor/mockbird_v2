import React from 'react';
import mockbirdMarkUrl from '../assets/mockbird-mark.svg';
import { withBasePath } from '../lib/basePath';

interface MockbirdMarkProps {
  className?: string;
}

export const MockbirdMark: React.FC<MockbirdMarkProps> = ({
  className = 'w-6 h-6 rounded-md shrink-0',
}) => {
  const src = mockbirdMarkUrl.startsWith('/') ? withBasePath(mockbirdMarkUrl) : mockbirdMarkUrl;
  return (
    <img
      src={src}
      alt="Mockbird"
      className={className}
      draggable={false}
    />
  );
};
